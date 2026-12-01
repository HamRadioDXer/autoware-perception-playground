#include "teaching_preview_gateway/preview_gateway_node.hpp"

#include "teaching_preview_gateway/preview_policy.hpp"

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <deque>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

#include "cv_bridge/cv_bridge.h"
#include "opencv2/imgcodecs.hpp"
#include "opencv2/imgproc.hpp"
#include "sensor_msgs/msg/compressed_image.hpp"
#include "sensor_msgs/msg/image.hpp"
#include "teaching_interfaces/msg/preview_status.hpp"
#include "teaching_interfaces/msg/preview_status_array.hpp"

using namespace std::chrono_literals;

namespace teaching_preview_gateway
{
namespace
{

namespace fs = std::filesystem;
using SteadyClock = std::chrono::steady_clock;

struct Channel
{
  std::string id;
  std::string topic;
  std::string source_type;
  fs::path output_path;
  mutable std::mutex mutex;
  std::deque<SteadyClock::time_point> arrivals;
  SteadyClock::time_point last_arrival{};
  SteadyClock::time_point last_output_attempt{};
  int64_t last_source_stamp_ns{0};
  int64_t last_output_ros_ns{0};
  uint64_t frame_count{0U};
  uint32_t source_width{0U};
  uint32_t source_height{0U};
  uint32_t output_width{0U};
  uint32_t output_height{0U};
  bool frame_available{false};
  std::string detail{"no real frame received"};
  rclcpp::SubscriptionBase::SharedPtr subscription;
};

builtin_interfaces::msg::Time time_from_ns(int64_t nanoseconds)
{
  builtin_interfaces::msg::Time result;
  if (nanoseconds > 0) {
    result.sec = static_cast<int32_t>(nanoseconds / 1000000000LL);
    result.nanosec = static_cast<uint32_t>(nanoseconds % 1000000000LL);
  }
  return result;
}

double rate_hz(const std::deque<SteadyClock::time_point> & arrivals)
{
  if (arrivals.size() < 2U) {
    return 0.0;
  }
  const auto seconds = std::chrono::duration<double>(arrivals.back() - arrivals.front()).count();
  return seconds > 0.0 ? static_cast<double>(arrivals.size() - 1U) / seconds : 0.0;
}

}  // namespace

class PreviewGatewayNode::Impl
{
public:
  explicit Impl(PreviewGatewayNode & node) : node_(node)
  {
    const auto ids = node_.declare_parameter<std::vector<std::string>>(
      "camera_ids", {"cam_front", "cam_front_left", "cam_front_right", "cam_rear_left",
        "cam_rear_right", "cam_rear"});
    const auto topics = node_.declare_parameter<std::vector<std::string>>(
      "camera_topics", {"/camera0/image_raw", "/camera1/image_raw", "/camera2/image_raw",
        "/camera3/image_raw", "/camera4/image_raw", "/camera5/image_raw"});
    const auto source_types = node_.declare_parameter<std::vector<std::string>>(
      "camera_source_types", std::vector<std::string>(6U, "sensor_msgs/msg/Image"));
    const bool require_six = node_.declare_parameter("require_six_cameras", true);
    const auto output_parameter = node_.declare_parameter(
      "output_directory", "/tmp/autonomous_teaching_platform/previews");
    if (!fs::path(output_parameter).is_absolute()) {
      throw std::invalid_argument("output_directory must be an absolute operator-controlled path");
    }
    fs::create_directories(output_parameter);
    output_directory_ = fs::weakly_canonical(output_parameter);
    const double requested_fps = node_.declare_parameter("max_fps", 5.0);
    max_fps_ = std::clamp(requested_fps, 0.1, 5.0);
    output_width_ = static_cast<int>(std::max<int64_t>(
        1, node_.declare_parameter("output_width", 640)));
    output_height_ = static_cast<int>(std::max<int64_t>(
        1, node_.declare_parameter("output_height", 360)));
    jpeg_quality_ = static_cast<int>(std::clamp<int64_t>(
        node_.declare_parameter("jpeg_quality", 80), 30, 95));
    timeout_ = std::chrono::milliseconds(std::max<int64_t>(
        1, node_.declare_parameter("timeout_ms", 2000)));
    rate_window_ = static_cast<std::size_t>(std::max<int64_t>(
        2, node_.declare_parameter("rate_window_size", 30)));
    if (ids.empty() || ids.size() != topics.size() || ids.size() != source_types.size()) {
      throw std::invalid_argument("camera_ids, camera_topics and camera_source_types must align");
    }
    if (require_six && ids.size() != 6U) {
      throw std::invalid_argument("experiment 1 preview configuration requires exactly six cameras");
    }
    std::set<std::string> unique_ids;
    std::set<std::string> unique_topics;
    for (std::size_t index = 0; index < ids.size(); ++index) {
      if (!is_safe_sensor_id(ids[index]) || topics[index].empty() || topics[index].front() != '/' ||
        !unique_ids.insert(ids[index]).second || !unique_topics.insert(topics[index]).second)
      {
        throw std::invalid_argument("camera IDs and absolute topics must be safe and unique");
      }
      if (source_types[index] != "sensor_msgs/msg/Image" &&
        source_types[index] != "sensor_msgs/msg/CompressedImage")
      {
        throw std::invalid_argument("preview accepts only Image or CompressedImage inputs");
      }
      auto channel = std::make_shared<Channel>();
      channel->id = ids[index];
      channel->topic = topics[index];
      channel->source_type = source_types[index];
      channel->output_path = output_directory_ / (ids[index] + ".jpg");
      create_subscription(channel);
      channels_.push_back(std::move(channel));
    }
    status_publisher_ = node_.create_publisher<teaching_interfaces::msg::PreviewStatusArray>(
      "/teaching/previews/status", rclcpp::QoS(1).reliable().transient_local());
    status_timer_ = node_.create_wall_timer(500ms, [this]() {publish_status();});
    RCLCPP_INFO(
      node_.get_logger(),
      "preview gateway writing only real decoded frames for %zu cameras at <= %.1f FPS to %s",
      channels_.size(), max_fps_, output_directory_.c_str());
    if (requested_fps > 5.0) {
      RCLCPP_WARN(node_.get_logger(), "max_fps was clamped to the experiment-1 safety limit of 5 FPS");
    }
  }

private:
  void create_subscription(const std::shared_ptr<Channel> & channel)
  {
    if (channel->source_type == "sensor_msgs/msg/Image") {
      channel->subscription = node_.create_subscription<sensor_msgs::msg::Image>(
        channel->topic, rclcpp::SensorDataQoS(),
        [this, channel](sensor_msgs::msg::Image::ConstSharedPtr message) {
          note_source(
            channel, message->width, message->height,
            rclcpp::Time(message->header.stamp).nanoseconds());
          if (!reserve_output_slot(channel)) {
            return;
          }
          try {
            const auto image = cv_bridge::toCvCopy(message, "bgr8")->image;
            encode_real_frame(channel, image);
          } catch (const std::exception & exception) {
            note_failure(channel, std::string("raw image conversion failed: ") + exception.what());
          }
        });
    } else {
      channel->subscription = node_.create_subscription<sensor_msgs::msg::CompressedImage>(
        channel->topic, rclcpp::SensorDataQoS(),
        [this, channel](sensor_msgs::msg::CompressedImage::ConstSharedPtr message) {
          note_source(channel, 0U, 0U, rclcpp::Time(message->header.stamp).nanoseconds());
          if (!reserve_output_slot(channel)) {
            return;
          }
          try {
            const auto image = cv::imdecode(message->data, cv::IMREAD_COLOR);
            if (image.empty()) {
              throw std::runtime_error("compressed payload could not be decoded");
            }
            {
              std::lock_guard<std::mutex> lock(channel->mutex);
              channel->source_width = static_cast<uint32_t>(image.cols);
              channel->source_height = static_cast<uint32_t>(image.rows);
            }
            encode_real_frame(channel, image);
          } catch (const std::exception & exception) {
            note_failure(channel, std::string("compressed image conversion failed: ") + exception.what());
          }
        });
    }
  }

  void note_source(
    const std::shared_ptr<Channel> & channel, uint32_t width, uint32_t height, int64_t stamp_ns)
  {
    std::lock_guard<std::mutex> lock(channel->mutex);
    const auto now = SteadyClock::now();
    channel->arrivals.push_back(now);
    while (channel->arrivals.size() > rate_window_) {
      channel->arrivals.pop_front();
    }
    channel->last_arrival = now;
    channel->last_source_stamp_ns = stamp_ns;
    channel->source_width = width;
    channel->source_height = height;
    ++channel->frame_count;
  }

  bool reserve_output_slot(const std::shared_ptr<Channel> & channel)
  {
    std::lock_guard<std::mutex> lock(channel->mutex);
    const auto now = SteadyClock::now();
    if (!preview_due(now, channel->last_output_attempt, max_fps_)) {
      return false;
    }
    channel->last_output_attempt = now;
    return true;
  }

  void encode_real_frame(const std::shared_ptr<Channel> & channel, const cv::Mat & source)
  {
    if (source.empty()) {
      throw std::runtime_error("source frame is empty");
    }
    cv::Mat resized;
    cv::resize(source, resized, cv::Size(output_width_, output_height_), 0.0, 0.0, cv::INTER_AREA);
    std::vector<unsigned char> jpeg;
    if (!cv::imencode(".jpg", resized, jpeg, {cv::IMWRITE_JPEG_QUALITY, jpeg_quality_}) ||
      jpeg.empty())
    {
      throw std::runtime_error("OpenCV JPEG encoder returned no data");
    }
    const auto temporary_path = channel->output_path.string() + ".tmp";
    {
      std::ofstream output(temporary_path, std::ios::binary | std::ios::trunc);
      output.write(reinterpret_cast<const char *>(jpeg.data()), static_cast<std::streamsize>(jpeg.size()));
      output.flush();
      if (!output) {
        throw std::runtime_error("failed writing temporary JPEG");
      }
    }
    std::error_code error;
    fs::rename(temporary_path, channel->output_path, error);
    if (error) {
      fs::remove(channel->output_path, error);
      error.clear();
      fs::rename(temporary_path, channel->output_path, error);
    }
    if (error) {
      throw std::runtime_error("failed committing JPEG: " + error.message());
    }
    // Source dimensions are published separately from the display-only JPEG.
    // An atomic sidecar lets HTTP readers reject stale/incompatible live sources.
    const auto meta_path = channel->output_path.parent_path() / (channel->id + ".json");
    const auto meta_tmp = meta_path.string() + ".tmp";
    { std::ofstream meta(meta_tmp, std::ios::trunc);
      meta << "{\"width\":" << source.cols << ",\"height\":" << source.rows << "}";
      meta.flush(); if (!meta) throw std::runtime_error("failed writing preview dimensions"); }
    fs::rename(meta_tmp, meta_path);
    std::lock_guard<std::mutex> lock(channel->mutex);
    channel->frame_available = true;
    channel->output_width = static_cast<uint32_t>(resized.cols);
    channel->output_height = static_cast<uint32_t>(resized.rows);
    channel->last_output_ros_ns = node_.now().nanoseconds();
    channel->detail = "real source frame decoded, resized and JPEG encoded";
  }

  void note_failure(const std::shared_ptr<Channel> & channel, std::string detail)
  {
    std::lock_guard<std::mutex> lock(channel->mutex);
    channel->frame_available = false;
    channel->detail = std::move(detail);
  }

  void publish_status()
  {
    teaching_interfaces::msg::PreviewStatusArray array;
    array.header.stamp = node_.now();
    array.header.frame_id = "teaching_preview_gateway";
    const auto now = SteadyClock::now();
    for (const auto & channel : channels_) {
      std::lock_guard<std::mutex> lock(channel->mutex);
      teaching_interfaces::msg::PreviewStatus status;
      status.sensor_id = channel->id;
      status.topic = channel->topic;
      status.source_type = channel->source_type;
      status.online = channel->frame_count > 0U && now - channel->last_arrival <= timeout_;
      status.frame_available = status.online && channel->frame_available;
      status.source_hz = rate_hz(channel->arrivals);
      status.source_width = channel->source_width;
      status.source_height = channel->source_height;
      status.output_width = channel->output_width;
      status.output_height = channel->output_height;
      status.frame_count = channel->frame_count;
      status.last_source_stamp = time_from_ns(channel->last_source_stamp_ns);
      status.last_output_time = time_from_ns(channel->last_output_ros_ns);
      status.output_path = channel->output_path.string();
      status.detail = channel->detail;
      array.previews.push_back(std::move(status));
    }
    status_publisher_->publish(array);
  }

  PreviewGatewayNode & node_;
  fs::path output_directory_;
  double max_fps_{5.0};
  int output_width_{640};
  int output_height_{360};
  int jpeg_quality_{80};
  std::chrono::milliseconds timeout_{2000};
  std::size_t rate_window_{30U};
  std::vector<std::shared_ptr<Channel>> channels_;
  rclcpp::Publisher<teaching_interfaces::msg::PreviewStatusArray>::SharedPtr status_publisher_;
  rclcpp::TimerBase::SharedPtr status_timer_;
};

PreviewGatewayNode::PreviewGatewayNode(const rclcpp::NodeOptions & options)
: Node("teaching_preview_gateway", options), impl_(std::make_unique<Impl>(*this))
{
}

PreviewGatewayNode::~PreviewGatewayNode() = default;

}  // namespace teaching_preview_gateway
