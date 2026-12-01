#include "teaching_sensor_agent/sensor_agent_node.hpp"

#include "teaching_sensor_agent/atomic_snapshot.hpp"
#include "teaching_sensor_agent/interface_diagnostics.hpp"
#include "teaching_sensor_agent/rate_tracker.hpp"
#include "teaching_sensor_agent/sensor_validity.hpp"
#include "teaching_sensor_agent/time_sync_window.hpp"


#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <deque>
#include <iomanip>
#include <limits>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "diagnostic_msgs/msg/diagnostic_array.hpp"
#include "diagnostic_msgs/msg/diagnostic_status.hpp"
#include "diagnostic_msgs/msg/key_value.hpp"
#include "can_msgs/msg/frame.hpp"
#include "sensor_msgs/msg/compressed_image.hpp"
#include "sensor_msgs/msg/image.hpp"
#include "sensor_msgs/msg/imu.hpp"
#include "sensor_msgs/msg/nav_sat_fix.hpp"
#include "sensor_msgs/msg/point_cloud2.hpp"
#include "teaching_interfaces/msg/sensor_status.hpp"
#include "teaching_interfaces/msg/sensor_status_array.hpp"
#include "teaching_interfaces/srv/check_connectivity.hpp"
#include "teaching_interfaces/srv/check_time_sync.hpp"

using namespace std::chrono_literals;

namespace teaching_sensor_agent
{
namespace
{

using SensorStatus = teaching_interfaces::msg::SensorStatus;

struct SensorConfig
{
  std::string id;
  std::string type;
  std::string topic;
  std::string message_type;
  std::string check_mode{"data"};
  std::string interface;
  bool required{true};
  double min_hz{0.0};
  double max_hz{0.0};
  std::chrono::milliseconds timeout{2000};
  std::size_t window_size{30U};
};

std::string json_escape(const std::string & input)
{
  std::ostringstream output;
  for (const unsigned char c : input) {
    switch (c) {
      case '\\': output << "\\\\"; break;
      case '"': output << "\\\""; break;
      case '\n': output << "\\n"; break;
      case '\r': output << "\\r"; break;
      case '\t': output << "\\t"; break;
      default:
        if (c < 0x20U) {
          output << "\\u" << std::hex << std::setw(4) << std::setfill('0')
                 << static_cast<int>(c) << std::dec;
        } else {
          output << c;
        }
    }
  }
  return output.str();
}

void append_json_number(std::ostringstream & output, const double value)
{
  if (std::isfinite(value)) {
    output << std::setprecision(12) << value;
  } else {
    output << "null";
  }
}

void append_json_time(
  std::ostringstream & output, const builtin_interfaces::msg::Time & value)
{
  output << "{\"sec\":" << value.sec << ",\"nanosec\":" << value.nanosec << '}';
}

builtin_interfaces::msg::Time time_from_ns(int64_t nanoseconds)
{
  builtin_interfaces::msg::Time result;
  if (nanoseconds <= 0) {
    return result;
  }
  result.sec = static_cast<int32_t>(nanoseconds / 1000000000LL);
  result.nanosec = static_cast<uint32_t>(nanoseconds % 1000000000LL);
  return result;
}

int64_t ns_from_time(const builtin_interfaces::msg::Time & value)
{
  return static_cast<int64_t>(value.sec) * 1000000000LL + value.nanosec;
}

template<typename T>
bool finite(const T value)
{
  return std::isfinite(static_cast<double>(value));
}

class SensorMonitor
{
public:
  explicit SensorMonitor(SensorConfig config)
  : config_(std::move(config)), rate_(config_.window_size) {}
  virtual ~SensorMonitor() = default;

  virtual void start(rclcpp::Node & node) = 0;

  const std::string & id() const {return config_.id;}
  const std::string & type() const {return config_.type;}

  std::vector<int64_t> header_stamps_ns() const
  {
    std::lock_guard<std::mutex> lock(mutex_);
    return rate_.message_stamps_ns();
  }

  virtual SensorStatus status(const rclcpp::Time & now_ros) const
  {
    std::lock_guard<std::mutex> lock(mutex_);
    SensorStatus result;
    result.sensor_id = config_.id;
    result.sensor_type = config_.type;
    result.topic = config_.topic;
    result.required = config_.required;
    const auto now_steady = RateTracker::Clock::now();
    result.online = !rate_.timed_out(now_steady, config_.timeout);
    result.hz = rate_.hz();
    result.expected_min_hz = config_.min_hz;
    result.expected_max_hz = config_.max_hz;
    result.message_count = rate_.message_count();
    result.last_message_stamp = time_from_ns(rate_.last_message_stamp_ns());
    result.last_arrival_time = time_from_ns(last_arrival_ros_ns_);
    if (rate_.last_message_stamp_ns() > 0) {
      result.latency_ms = static_cast<double>(
        now_ros.nanoseconds() - rate_.last_message_stamp_ns()) / 1.0e6;
    } else {
      result.latency_ms = -1.0;
    }
    if (config_.min_hz > 0.0 && result.hz < config_.min_hz) {
      result.packet_loss_percent = static_cast<float>(std::clamp(
          (config_.min_hz - result.hz) * 100.0 / config_.min_hz, 0.0, 100.0));
    } else {
      result.packet_loss_percent = 0.0F;
    }

    if (result.message_count == 0U) {
      result.quality_level = SensorStatus::QUALITY_UNKNOWN;
      result.quality = "UNKNOWN";
    } else if (!result.online || !data_valid_) {
      result.quality_level = SensorStatus::QUALITY_FAIL;
      result.quality = "FAIL";
    } else if (
      (config_.min_hz > 0.0 && result.hz < config_.min_hz) ||
      (config_.max_hz > 0.0 && result.hz > config_.max_hz))
    {
      result.quality_level = SensorStatus::QUALITY_WARN;
      result.quality = "WARN";
    } else {
      result.quality_level = SensorStatus::QUALITY_PASS;
      result.quality = "PASS";
    }
    std::ostringstream detail;
    detail << "{\"age_ms\":" << rate_.age_ms(now_steady)
           << ",\"data_valid\":" << (data_valid_ ? "true" : "false")
           << ",\"detail\":\"" << json_escape(detail_) << "\"}";
    result.detail_json = detail.str();
    return result;
  }

protected:
  void observe(int64_t message_stamp_ns, int64_t arrival_ros_ns, bool valid, std::string detail)
  {
    std::lock_guard<std::mutex> lock(mutex_);
    rate_.observe(RateTracker::Clock::now(), message_stamp_ns);
    last_arrival_ros_ns_ = arrival_ros_ns;
    data_valid_ = valid;
    detail_ = std::move(detail);
  }

  void update_detail(bool valid, std::string detail)
  {
    std::lock_guard<std::mutex> lock(mutex_);
    data_valid_ = valid;
    detail_ = std::move(detail);
  }


  SensorConfig config_;
  mutable std::mutex mutex_;
  RateTracker rate_;
  int64_t last_arrival_ros_ns_{0};
  bool data_valid_{false};
  std::string detail_{"no message received"};
  rclcpp::SubscriptionBase::SharedPtr subscription_;
};

class ImageMonitor : public SensorMonitor
{
public:
  explicit ImageMonitor(SensorConfig config) : SensorMonitor(std::move(config)) {}

  void start(rclcpp::Node & node) override
  {
    node_ = &node;
    if (config_.message_type == "sensor_msgs/msg/CompressedImage") {
      subscription_ = node.create_subscription<sensor_msgs::msg::CompressedImage>(
        config_.topic, rclcpp::SensorDataQoS(),
        [this](sensor_msgs::msg::CompressedImage::ConstSharedPtr message) {
          const bool valid = !message->data.empty();
          std::ostringstream detail;
          detail << "compressed bytes=" << message->data.size() << " format=" << message->format;
          observe(
            rclcpp::Time(message->header.stamp).nanoseconds(), node_->now().nanoseconds(), valid,
            detail.str());
        });
    } else {
      subscription_ = node.create_subscription<sensor_msgs::msg::Image>(
        config_.topic, rclcpp::SensorDataQoS(),
        [this](sensor_msgs::msg::Image::ConstSharedPtr message) {
          const bool valid = message->width > 0U && message->height > 0U &&
            message->step > 0U && !message->data.empty();
          std::ostringstream detail;
          detail << "width=" << message->width << " height=" << message->height
                 << " encoding=" << message->encoding << " bytes=" << message->data.size();
          observe(
            rclcpp::Time(message->header.stamp).nanoseconds(), node_->now().nanoseconds(), valid,
            detail.str());
        });
    }
  }

private:
  rclcpp::Node * node_{nullptr};
};

class PointCloudMonitor : public SensorMonitor
{
public:
  explicit PointCloudMonitor(SensorConfig config) : SensorMonitor(std::move(config)) {}

  void start(rclcpp::Node & node) override
  {
    node_ = &node;
    subscription_ = node.create_subscription<sensor_msgs::msg::PointCloud2>(
      config_.topic, rclcpp::SensorDataQoS(),
      [this](sensor_msgs::msg::PointCloud2::ConstSharedPtr message) {
        const uint64_t points = static_cast<uint64_t>(message->width) * message->height;
        const bool valid = points > 0U && message->point_step > 0U && !message->data.empty() &&
          message->row_step >= message->width * message->point_step;
        std::ostringstream detail;
        detail << "points=" << points << " point_step=" << message->point_step
               << " bytes=" << message->data.size() << " frame_id=" << message->header.frame_id;
        observe(
          rclcpp::Time(message->header.stamp).nanoseconds(), node_->now().nanoseconds(), valid,
          detail.str());
      });
  }

private:
  rclcpp::Node * node_{nullptr};
};

class ImuMonitor : public SensorMonitor
{
public:
  explicit ImuMonitor(SensorConfig config) : SensorMonitor(std::move(config)) {}

  void start(rclcpp::Node & node) override
  {
    node_ = &node;
    subscription_ = node.create_subscription<sensor_msgs::msg::Imu>(
      config_.topic, rclcpp::SensorDataQoS(),
      [this](sensor_msgs::msg::Imu::ConstSharedPtr message) {
        const bool valid = finite(message->angular_velocity.x) &&
          finite(message->angular_velocity.y) && finite(message->angular_velocity.z) &&
          finite(message->linear_acceleration.x) && finite(message->linear_acceleration.y) &&
          finite(message->linear_acceleration.z) && finite(message->orientation.x) &&
          finite(message->orientation.y) && finite(message->orientation.z) &&
          finite(message->orientation.w);
        std::ostringstream detail;
        detail << "angular_velocity=[" << message->angular_velocity.x << ','
               << message->angular_velocity.y << ',' << message->angular_velocity.z << ']'
               << " linear_acceleration=[" << message->linear_acceleration.x << ','
               << message->linear_acceleration.y << ',' << message->linear_acceleration.z << ']';
        observe(
          rclcpp::Time(message->header.stamp).nanoseconds(), node_->now().nanoseconds(), valid,
          detail.str());
      });
  }

private:
  rclcpp::Node * node_{nullptr};
};

class GnssMonitor : public SensorMonitor
{
public:
  explicit GnssMonitor(SensorConfig config) : SensorMonitor(std::move(config)) {}

  void start(rclcpp::Node & node) override
  {
    node_ = &node;
    subscription_ = node.create_subscription<sensor_msgs::msg::NavSatFix>(
      config_.topic, rclcpp::SensorDataQoS(),
      [this](sensor_msgs::msg::NavSatFix::ConstSharedPtr message) {
        const bool valid = gnss_sample_valid(*message, config_.check_mode);
        std::ostringstream detail;
        detail << "status=" << static_cast<int>(message->status.status)
               << " service=" << message->status.service << " latitude=" << message->latitude
               << " longitude=" << message->longitude << " altitude=" << message->altitude
               << " check_mode=" << config_.check_mode;
        observe(
          rclcpp::Time(message->header.stamp).nanoseconds(), node_->now().nanoseconds(), valid,
          detail.str());
      });
  }

private:
  rclcpp::Node * node_{nullptr};
};

class CanMonitor : public SensorMonitor
{
public:
  explicit CanMonitor(SensorConfig config) : SensorMonitor(std::move(config)) {}
  void start(rclcpp::Node & node) override
  {
    subscription_ = node.create_subscription<can_msgs::msg::Frame>(
      config_.topic, rclcpp::SensorDataQoS(),
      [this, &node](can_msgs::msg::Frame::ConstSharedPtr message) {
        const bool valid = message->dlc <= 8U && !message->is_error &&
          message->id <= (message->is_extended ? 0x1fffffffU : 0x7ffU);
        std::ostringstream detail;
        detail << "ROS2 CAN id=0x" << std::hex << message->id << std::dec
               << " dlc=" << static_cast<unsigned int>(message->dlc)
               << " error=" << message->is_error << " mode=read_only";
        observe(rclcpp::Time(message->header.stamp).nanoseconds(), node.now().nanoseconds(),
          valid, detail.str());
      });
  }
};

std::vector<std::string> default_ids()
{
  return {"cam_front", "cam_front_left", "cam_front_right", "cam_rear_left", "cam_rear_right",
    "cam_rear", "lidar_main", "imu_main", "gnss_main", "can_main"};
}

std::vector<std::string> default_types()
{
  return {"camera", "camera", "camera", "camera", "camera", "camera", "lidar", "imu", "gnss",
    "can"};
}

std::vector<std::string> default_topics()
{
  return {"/camera0/image_raw", "/camera1/image_raw", "/camera2/image_raw", "/camera3/image_raw",
    "/camera4/image_raw", "/camera5/image_raw", "/sensing/lidar/top/concatenated/pointcloud",
    "/sensing/imu/imu_data", "/rtk_nav_fix_data", "/from_can_bus"};
}

std::vector<std::string> default_message_types()
{
  return {"sensor_msgs/msg/Image", "sensor_msgs/msg/Image", "sensor_msgs/msg/Image",
    "sensor_msgs/msg/Image", "sensor_msgs/msg/Image", "sensor_msgs/msg/Image",
    "sensor_msgs/msg/PointCloud2", "sensor_msgs/msg/Imu", "sensor_msgs/msg/NavSatFix", "can_msgs/msg/Frame"};
}

std::vector<std::string> default_check_modes()
{
  return {"data", "data", "data", "data", "data", "data", "data", "data",
    "connectivity", "connectivity"};
}

std::vector<std::string> default_interfaces()
{
  return {"", "", "", "", "", "", "", "", "", "can0"};
}


}  // namespace

class SensorAgentNode::Impl
{
public:
  explicit Impl(SensorAgentNode & node) : node_(node)
  {
    const auto ids = node_.declare_parameter("sensor_ids", default_ids());
    const auto types = node_.declare_parameter("sensor_types", default_types());
    const auto topics = node_.declare_parameter("sensor_topics", default_topics());
    const auto message_types = node_.declare_parameter("sensor_message_types", default_message_types());
    const auto check_modes = node_.declare_parameter("sensor_check_modes", default_check_modes());
    const auto interfaces = node_.declare_parameter("sensor_interfaces", default_interfaces());
    const auto required = node_.declare_parameter<std::vector<int64_t>>(
      "sensor_required", std::vector<int64_t>(ids.size(), 1));
    const auto min_hz = node_.declare_parameter<std::vector<double>>(
      "sensor_min_hz", {20.0, 20.0, 20.0, 20.0, 20.0, 20.0, 8.0, 50.0, 1.0, 1.0});
    const auto max_hz = node_.declare_parameter<std::vector<double>>(
      "sensor_max_hz", std::vector<double>(ids.size(), 0.0));
    const auto timeout_ms = node_.declare_parameter<std::vector<double>>(
      "sensor_timeout_ms", {2000.0, 2000.0, 2000.0, 2000.0, 2000.0, 2000.0,
        2000.0, 1000.0, 3000.0, 3000.0});
    const auto window_sizes = node_.declare_parameter<std::vector<int64_t>>(
      "sensor_window_sizes", {30, 30, 30, 30, 30, 30, 20, 100, 20, 20});
    configured_sync_threshold_ms_ = node_.declare_parameter("time_sync.max_skew_ms", 20.0);
    const auto publish_period_ms = node_.declare_parameter("publish_period_ms", 500);
    snapshot_path_ = node_.declare_parameter(
      "snapshot_path", std::string("/tmp/teaching_sensor_agent/status.json"));
    const auto network_interfaces = node_.declare_parameter<std::vector<std::string>>(
      "network_interfaces", {"enP1p1s0"});
    const auto network_expected_ips = node_.declare_parameter<std::vector<std::string>>(
      "network_expected_ips", {"192.168.10.10/24"});
    const auto network_required = node_.declare_parameter<std::vector<int64_t>>(
      "network_required", {1});
    const auto serial_devices = node_.declare_parameter<std::vector<std::string>>(
      "serial_devices", {"/dev/ttyTHS1"});
    const auto serial_probe_modes = node_.declare_parameter<std::vector<std::string>>(
      "serial_probe_modes", {"stat_only"});
    const auto serial_required = node_.declare_parameter<std::vector<int64_t>>(
      "serial_required", {1});
    const auto network_names = node_.declare_parameter<std::vector<std::string>>(
      "network_diagnostic_names", {"network/enP1p1s0"});
    const auto serial_names = node_.declare_parameter<std::vector<std::string>>(
      "serial_diagnostic_names", {"serial/ttyTHS1"});
    diagnostic_topic_ = node_.declare_parameter("interface_diagnostics_topic",
      "/teaching/diagnostics/interfaces");
    diagnostic_timeout_ms_ = node_.declare_parameter("interface_diagnostics_timeout_ms", 2000.0);
    if (diagnostic_timeout_ms_ <= 0 || diagnostic_topic_.empty()) {
      throw std::invalid_argument("diagnostic topic and positive timeout are required");
    }
    skew_window_size_ = static_cast<std::size_t>(std::max<int64_t>(
        2, node_.declare_parameter("time_sync.window_size", 100)));

    const auto expected_size = ids.size();
    if (expected_size == 0U || types.size() != expected_size || topics.size() != expected_size ||
      message_types.size() != expected_size || check_modes.size() != expected_size ||
      interfaces.size() != expected_size ||
      required.size() != expected_size ||
      min_hz.size() != expected_size || max_hz.size() != expected_size ||
      timeout_ms.size() != expected_size || window_sizes.size() != expected_size)
    {
      throw std::invalid_argument("all sensor_* parameter arrays must have the same non-zero size");
    }
    std::set<std::string> unique_ids;
    for (std::size_t i = 0; i < expected_size; ++i) {
      if (ids[i].empty() || !unique_ids.insert(ids[i]).second) {
        throw std::invalid_argument("sensor IDs must be non-empty and unique");
      }
      SensorConfig config;
      config.id = ids[i];
      config.type = types[i];
      config.topic = topics[i];
      config.message_type = message_types[i];
      config.check_mode = check_modes[i];
      config.interface = interfaces[i];
      config.required = required[i] != 0;
      config.min_hz = std::max(0.0, min_hz[i]);
      config.max_hz = std::max(0.0, max_hz[i]);
      config.timeout = std::chrono::milliseconds(
        static_cast<int64_t>(std::max(1.0, timeout_ms[i])));
      config.window_size = static_cast<std::size_t>(std::max<int64_t>(2, window_sizes[i]));
      last_online_[config.id] = false;
      monitors_.push_back(make_monitor(std::move(config)));
    }
    if (network_interfaces.size() != network_expected_ips.size() ||
      network_interfaces.size() != network_required.size() || network_interfaces.size() != network_names.size())
    {
      throw std::invalid_argument("network_* parameter arrays must have the same size");
    }
    for (std::size_t i = 0; i < network_interfaces.size(); ++i) {
      network_configs_.push_back(
        {network_interfaces[i], network_expected_ips[i], network_required[i] != 0, false, {}, "UNKNOWN", diagnostic_topic_, network_names[i]});
    }
    if (serial_devices.size() != serial_probe_modes.size() ||
      serial_devices.size() != serial_required.size() || serial_devices.size() != serial_names.size())
    {
      throw std::invalid_argument("serial_* parameter arrays must have the same size");
    }
    for (std::size_t i = 0; i < serial_devices.size(); ++i) {
      serial_configs_.push_back(
        {serial_devices[i], serial_probe_modes[i], serial_required[i] != 0, false, {}, "UNKNOWN", diagnostic_topic_, serial_names[i]});
    }
    for (auto & monitor : monitors_) {
      monitor->start(node_);
    }

    status_publisher_ = node_.create_publisher<teaching_interfaces::msg::SensorStatusArray>(
      "/teaching/diagnostics/sensors", rclcpp::QoS(1).reliable().transient_local());
    diagnostics_publisher_ = node_.create_publisher<diagnostic_msgs::msg::DiagnosticArray>(
      "/diagnostics", rclcpp::QoS(10));
    connectivity_service_ = node_.create_service<teaching_interfaces::srv::CheckConnectivity>(
      "/teaching/run_connectivity_check",
      [this](
        const teaching_interfaces::srv::CheckConnectivity::Request::SharedPtr request,
        teaching_interfaces::srv::CheckConnectivity::Response::SharedPtr response)
      {handle_connectivity(*request, *response);});
    time_sync_service_ = node_.create_service<teaching_interfaces::srv::CheckTimeSync>(
      "/teaching/run_time_sync_check",
      [this](
        const teaching_interfaces::srv::CheckTimeSync::Request::SharedPtr request,
        teaching_interfaces::srv::CheckTimeSync::Response::SharedPtr response)
      {handle_time_sync(*request, *response);});
    publish_timer_ = node_.create_wall_timer(
      std::chrono::milliseconds(std::max<int64_t>(50, publish_period_ms)),
      [this]() {publish_status();});
    interface_subscription_ = node_.create_subscription<diagnostic_msgs::msg::DiagnosticArray>(
      diagnostic_topic_, rclcpp::SensorDataQoS(),
      [this](diagnostic_msgs::msg::DiagnosticArray::ConstSharedPtr message) {
        std::lock_guard<std::mutex> lock(diagnostic_mutex_);
        interface_diagnostics_.receive(*message, InterfaceDiagnostics::Clock::now());
      });
    RCLCPP_INFO(
      node_.get_logger(), "teaching sensor agent monitoring %zu configured sensors", monitors_.size());
  }

private:
  std::shared_ptr<SensorMonitor> make_monitor(SensorConfig config)
  {
    if (config.type == "camera" &&
      (config.message_type == "sensor_msgs/msg/Image" ||
      config.message_type == "sensor_msgs/msg/CompressedImage"))
    {
      return std::make_shared<ImageMonitor>(std::move(config));
    }
    if (config.type == "lidar" && config.message_type == "sensor_msgs/msg/PointCloud2") {
      return std::make_shared<PointCloudMonitor>(std::move(config));
    }
    if (config.type == "imu" && config.message_type == "sensor_msgs/msg/Imu") {
      return std::make_shared<ImuMonitor>(std::move(config));
    }
    if (config.type == "gnss" && config.message_type == "sensor_msgs/msg/NavSatFix") {
      return std::make_shared<GnssMonitor>(std::move(config));
    }
    if (config.type == "can" && config.message_type == "can_msgs/msg/Frame") {
      return std::make_shared<CanMonitor>(std::move(config));
    }
    throw std::invalid_argument(
            "unsupported sensor type/message pair for " + config.id + ": " + config.type + "/" +
            config.message_type);
  }

  std::vector<SensorStatus> current_statuses() const
  {
    std::vector<SensorStatus> statuses;
    statuses.reserve(monitors_.size());
    const auto now = node_.now();
    for (const auto & monitor : monitors_) {
      statuses.push_back(monitor->status(now));
    }
    return statuses;
  }

  TimeSyncWindowResult calculate_time_sync(
    const std::vector<SensorStatus> & statuses, const std::vector<std::string> & requested_ids,
    std::string & error) const
  {
    std::set<std::string> requested(requested_ids.begin(), requested_ids.end());
    std::set<std::string> found;
    std::set<std::string> online_timestamped;
    for (const auto & status : statuses) {
      if (!requested.empty() && requested.count(status.sensor_id) == 0U) {
        continue;
      }
      found.insert(status.sensor_id);
      if (status.online && status.sensor_type != "can") {
        online_timestamped.insert(status.sensor_id);
      }
    }
    for (const auto & id : requested) {
      if (found.count(id) == 0U) {
        error = "unknown sensor_id: " + id;
        return {};
      }
    }
    std::map<std::string, std::vector<int64_t>> histories;
    for (const auto & monitor : monitors_) {
      if (online_timestamped.count(monitor->id()) != 0U) {
        histories.emplace(monitor->id(), monitor->header_stamps_ns());
      }
    }
    auto result = nearest_neighbor_time_sync(histories);
    if (!result.available) {
      error = "at least two online sensors with non-zero header timestamps are required";
    }
    return result;
  }

  std::vector<AuxiliaryCheck> network_diagnostics() const
  {
    std::lock_guard<std::mutex> lock(diagnostic_mutex_);
    std::vector<AuxiliaryCheck> results;
    results.reserve(network_configs_.size());
    for (const auto & config : network_configs_) {
      results.push_back(interface_diagnostics_.evaluate(config, InterfaceDiagnostics::Clock::now(), node_.now().nanoseconds(), diagnostic_timeout_ms_));
    }
    return results;
  }

  std::vector<AuxiliaryCheck> serial_diagnostics() const
  {
    std::lock_guard<std::mutex> lock(diagnostic_mutex_);
    std::vector<AuxiliaryCheck> results;
    results.reserve(serial_configs_.size());
    for (const auto & config : serial_configs_) {
      results.push_back(interface_diagnostics_.evaluate(config, InterfaceDiagnostics::Clock::now(), node_.now().nanoseconds(), diagnostic_timeout_ms_));
    }
    return results;
  }

  static bool required_checks_pass(const std::vector<AuxiliaryCheck> & checks)
  {
    return std::all_of(checks.begin(), checks.end(), [](const auto & check) {
      return !check.required || check.pass;
    });
  }

  void publish_status()
  {
    const auto statuses = current_statuses();
    teaching_interfaces::msg::SensorStatusArray aggregate;
    aggregate.header.stamp = node_.now();
    aggregate.header.frame_id = "teaching_sensor_agent";
    aggregate.sensors = statuses;
    aggregate.all_required_online = true;
    std::size_t online_count = 0U;
    for (const auto & status : statuses) {
      const bool was_online = last_online_[status.sensor_id];
      if (status.online && !was_online) {
        RCLCPP_INFO(
          node_.get_logger(), "sensor %s is online (%.2f Hz)", status.sensor_id.c_str(), status.hz);
      } else if (!status.online && was_online) {
        RCLCPP_WARN(node_.get_logger(), "sensor %s timed out", status.sensor_id.c_str());
      }
      last_online_[status.sensor_id] = status.online;
      if (status.online) {
        ++online_count;
      }
      if (status.required && (!status.online || status.quality_level == SensorStatus::QUALITY_FAIL)) {
        aggregate.all_required_online = false;
      }
    }
    std::string skew_error;
    const auto time_sync = calculate_time_sync(statuses, {}, skew_error);
    if (time_sync.available) {
      std::lock_guard<std::mutex> lock(skew_mutex_);
      skew_history_.push_back(time_sync.p95_ms);
      while (skew_history_.size() > skew_window_size_) {
        skew_history_.pop_front();
      }
    }
    {
      std::lock_guard<std::mutex> lock(skew_mutex_);
      aggregate.current_timestamp_skew_ms = time_sync.p95_ms;
      aggregate.timestamp_skew_samples = time_sync.sample_count;
      if (!skew_history_.empty()) {
        double total = 0.0;
        double maximum = 0.0;
        for (const double value : skew_history_) {
          total += value;
          maximum = std::max(maximum, value);
        }
        aggregate.mean_timestamp_skew_ms = total / static_cast<double>(skew_history_.size());
        aggregate.max_timestamp_skew_ms = maximum;
      }
    }
    const auto network = network_diagnostics();
    const auto serial = serial_diagnostics();
    const bool auxiliary_online = required_checks_pass(network) && required_checks_pass(serial);
    aggregate.all_required_online = aggregate.all_required_online && auxiliary_online;
    std::ostringstream summary;
    summary << "{\"configured\":" << statuses.size() << ",\"online\":" << online_count
            << ",\"all_required_online\":"
            << (aggregate.all_required_online ? "true" : "false")
            << ",\"network_pass\":" << (required_checks_pass(network) ? "true" : "false")
            << ",\"serial_pass\":" << (required_checks_pass(serial) ? "true" : "false")
            << ",\"sync_available\":" << (skew_error.empty() ? "true" : "false") << '}';
    aggregate.summary_json = summary.str();
    status_publisher_->publish(aggregate);
    publish_diagnostics(statuses);
    publish_snapshot(aggregate, time_sync, network, serial);
  }

  std::string snapshot_json(
    const teaching_interfaces::msg::SensorStatusArray & aggregate,
    const TimeSyncWindowResult & time_sync, const std::vector<AuxiliaryCheck> & network,
    const std::vector<AuxiliaryCheck> & serial) const
  {
    std::ostringstream output;
    const int64_t generated_at_ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
      std::chrono::system_clock::now().time_since_epoch()).count();

    output << "{\"schema\":1,\"acquisition_mode\":\"ros2_topics\",\"generated_at\":" << generated_at_ns
           << ",\"all_required_online\":"
           << (aggregate.all_required_online ? "true" : "false")
           << ",\"current_timestamp_skew_ms\":";
    append_json_number(output, aggregate.current_timestamp_skew_ms);
    output << ",\"mean_timestamp_skew_ms\":";
    append_json_number(output, aggregate.mean_timestamp_skew_ms);
    output << ",\"max_timestamp_skew_ms\":";
    append_json_number(output, aggregate.max_timestamp_skew_ms);
    output << ",\"timestamp_skew_samples\":" << aggregate.timestamp_skew_samples
           << ",\"summary_json\":\"" << json_escape(aggregate.summary_json)
           << "\",\"sensors\":[";

    bool first = true;
    for (const auto & status : aggregate.sensors) {
      if (!first) {
        output << ',';
      }
      first = false;
      const auto last_stamp_ns = ns_from_time(status.last_message_stamp);
      const auto last_arrival_ns = ns_from_time(status.last_arrival_time);
      output << "{\"sensor_id\":\"" << json_escape(status.sensor_id)
             << "\",\"sensor_type\":\"" << json_escape(status.sensor_type)
             << "\",\"topic\":\"" << json_escape(status.topic)
             << "\",\"source_kind\":\"ros2_topic\",\"required\":" << (status.required ? "true" : "false")
             << ",\"online\":" << (status.quality == "UNKNOWN" ? "null" : status.online ? "true" : "false") << ",\"hz\":";
      append_json_number(output, status.hz);
      output << ",\"expected_min_hz\":";
      append_json_number(output, status.expected_min_hz);
      output << ",\"expected_max_hz\":";
      append_json_number(output, status.expected_max_hz);
      output << ",\"latency_ms\":";
      append_json_number(output, status.latency_ms);
      output << ",\"last_message_stamp\":";
      append_json_time(output, status.last_message_stamp);
      output << ",\"last_timestamp_ns\":" << last_stamp_ns
             << ",\"last_arrival_time\":";
      append_json_time(output, status.last_arrival_time);
      output << ",\"last_arrival_time_ns\":" << last_arrival_ns
             << ",\"message_count\":" << status.message_count
             << ",\"packet_loss_percent\":";
      append_json_number(output, status.packet_loss_percent);
      output << ",\"quality_level\":" << static_cast<unsigned int>(status.quality_level)
             << ",\"quality\":\"" << json_escape(status.quality)
             << "\",\"detail\":\"" << json_escape(status.detail_json)
             << "\",\"detail_json\":\"" << json_escape(status.detail_json) << "\"}";
    }

    output << "],\"time_sync\":{\"offsets_ms\":{";
    first = true;
    for (const auto & [sensor_id, offset_ms] : time_sync.offsets_ms) {
      if (!first) {
        output << ',';
      }
      first = false;
      output << '\"' << json_escape(sensor_id) << "\":";
      append_json_number(output, offset_ms);
    }
    output << "},\"max_offset_ms\":";
    if (!time_sync.available) {
      output << "null";
    } else {
      append_json_number(output, time_sync.max_ms);
    }
    output << ",\"p95_offset_ms\":";
    if (!time_sync.available) {
      output << "null";
    } else {
      append_json_number(output, time_sync.p95_ms);
    }
    output << ",\"sample_count\":" << time_sync.sample_count << "},\"network\":[";
    append_auxiliary_json(output, network, "interface");
    output << "],\"serial\":[";
    append_auxiliary_json(output, serial, "device");
    output << "]}\n";
    return output.str();
  }

  static void append_auxiliary_json(
    std::ostringstream & output, const std::vector<AuxiliaryCheck> & checks,
    const std::string & id_key)
  {
    for (std::size_t i = 0; i < checks.size(); ++i) {
      if (i != 0U) {
        output << ',';
      }
      output << "{\"" << id_key << "\":\"" << json_escape(checks[i].id)
             << "\",\"expected\":\"" << json_escape(checks[i].expected)
             << "\",\"required\":" << (checks[i].required ? "true" : "false")
             << ",\"pass\":" << (checks[i].pass ? "true" : "false")
             << ",\"quality\":\"" << json_escape(checks[i].quality)
             << "\",\"source_kind\":\"ros2_topic\",\"topic\":\"" << json_escape(checks[i].topic)
             << "\",\"diagnostic_name\":\"" << json_escape(checks[i].diagnostic_name)
             << "\",\"age_ms\":" << checks[i].age_ms
             << ",\"detail\":\"" << json_escape(checks[i].detail) << "\"}";
    }
  }

  void publish_snapshot(
    const teaching_interfaces::msg::SensorStatusArray & aggregate,
    const TimeSyncWindowResult & time_sync, const std::vector<AuxiliaryCheck> & network,
    const std::vector<AuxiliaryCheck> & serial)
  {
    if (snapshot_path_.empty()) {
      return;
    }
    std::string error;
    if (!atomic_write_snapshot(snapshot_path_, snapshot_json(aggregate, time_sync, network, serial), error)) {
      RCLCPP_WARN_THROTTLE(
        node_.get_logger(), *node_.get_clock(), 5000, "sensor snapshot write failed: %s",
        error.c_str());
    }
  }

  void publish_diagnostics(const std::vector<SensorStatus> & statuses)
  {
    diagnostic_msgs::msg::DiagnosticArray diagnostics;
    diagnostics.header.stamp = node_.now();
    for (const auto & status : statuses) {
      diagnostic_msgs::msg::DiagnosticStatus item;
      item.name = "teaching/sensors/" + status.sensor_id;
      item.hardware_id = status.sensor_id;
      if (status.quality_level == SensorStatus::QUALITY_PASS) {
        item.level = diagnostic_msgs::msg::DiagnosticStatus::OK;
      } else if (status.quality_level == SensorStatus::QUALITY_WARN) {
        item.level = diagnostic_msgs::msg::DiagnosticStatus::WARN;
      } else {
        item.level = diagnostic_msgs::msg::DiagnosticStatus::ERROR;
      }
      item.message = status.quality;
      auto add_value = [&item](const std::string & key, const std::string & value) {
          diagnostic_msgs::msg::KeyValue entry;
          entry.key = key;
          entry.value = value;
          item.values.push_back(std::move(entry));
        };
      add_value("topic", status.topic);
      add_value("online", status.online ? "true" : "false");
      add_value("hz", std::to_string(status.hz));
      add_value("message_count", std::to_string(status.message_count));
      add_value("detail_json", status.detail_json);
      diagnostics.status.push_back(std::move(item));
    }
    diagnostics_publisher_->publish(diagnostics);
  }

  void handle_connectivity(
    const teaching_interfaces::srv::CheckConnectivity::Request & request,
    teaching_interfaces::srv::CheckConnectivity::Response & response) const
  {
    const auto statuses = current_statuses();
    const std::set<std::string> requested(request.sensor_ids.begin(), request.sensor_ids.end());
    std::set<std::string> found;
    response.success = true;
    for (const auto & status : statuses) {
      if (!requested.empty() && requested.count(status.sensor_id) == 0U) {
        continue;
      }
      found.insert(status.sensor_id);
      response.sensors.push_back(status);
      response.success = response.success && status.online;
    }
    for (const auto & id : requested) {
      if (found.count(id) == 0U) {
        response.success = false;
        response.message = "unknown sensor_id: " + id;
        return;
      }
    }
    const auto network = network_diagnostics();
    const auto serial = serial_diagnostics();
    const bool network_pass = required_checks_pass(network);
    const bool serial_pass = required_checks_pass(serial);
    response.success = response.success && network_pass && serial_pass;
    std::ostringstream message;
    message << "{\"sensors_pass\":"
            << (std::all_of(response.sensors.begin(), response.sensors.end(),
          [](const auto & status) {return status.online;}) ? "true" : "false")
            << ",\"network_pass\":" << (network_pass ? "true" : "false")
            << ",\"serial_pass\":" << (serial_pass ? "true" : "false") << '}';
    response.message = message.str();
  }

  void handle_time_sync(
    const teaching_interfaces::srv::CheckTimeSync::Request & request,
    teaching_interfaces::srv::CheckTimeSync::Response & response) const
  {
    const auto statuses = current_statuses();
    std::string error;
    const auto result = calculate_time_sync(statuses, request.sensor_ids, error);
    if (!result.available) {
      response.success = false;
      response.message = error;
      return;
    }
    response.observed_skew_ms = result.p95_ms;
    response.max_skew_ms = result.max_ms;
    response.sample_count = result.sample_count;
    const double threshold = request.max_allowed_skew_ms > 0.0 ?
      request.max_allowed_skew_ms : configured_sync_threshold_ms_;
    {
      std::lock_guard<std::mutex> lock(skew_mutex_);
      if (!skew_history_.empty()) {
        double total = 0.0;
        for (const auto value : skew_history_) {
          total += value;
        }
        response.mean_skew_ms = total / static_cast<double>(skew_history_.size());
      }
    }
    response.success = response.observed_skew_ms <= threshold;
    std::ostringstream message;
    message << "window nearest-neighbor p95 " << response.observed_skew_ms
            << " ms; max " << response.max_skew_ms << " ms; allowed " << threshold << " ms";
    response.message = message.str();
  }

  SensorAgentNode & node_;
  std::vector<std::shared_ptr<SensorMonitor>> monitors_;
  std::map<std::string, bool> last_online_;
  std::vector<AuxiliaryCheck> network_configs_;
  std::vector<AuxiliaryCheck> serial_configs_;
  std::string snapshot_path_;
  double configured_sync_threshold_ms_{20.0};
  std::size_t skew_window_size_{100U};
  mutable std::mutex skew_mutex_;
  mutable std::deque<double> skew_history_;
  rclcpp::Publisher<teaching_interfaces::msg::SensorStatusArray>::SharedPtr status_publisher_;
  rclcpp::Publisher<diagnostic_msgs::msg::DiagnosticArray>::SharedPtr diagnostics_publisher_;
  rclcpp::Service<teaching_interfaces::srv::CheckConnectivity>::SharedPtr connectivity_service_;
  rclcpp::Service<teaching_interfaces::srv::CheckTimeSync>::SharedPtr time_sync_service_;
  rclcpp::TimerBase::SharedPtr publish_timer_;
  std::string diagnostic_topic_;
  double diagnostic_timeout_ms_{2000.0};
  InterfaceDiagnostics interface_diagnostics_;
  mutable std::mutex diagnostic_mutex_;
  rclcpp::Subscription<diagnostic_msgs::msg::DiagnosticArray>::SharedPtr interface_subscription_;
};

SensorAgentNode::SensorAgentNode(const rclcpp::NodeOptions & options)
: Node("teaching_sensor_agent", options), impl_(std::make_unique<Impl>(*this))
{
}

SensorAgentNode::~SensorAgentNode() = default;

}  // namespace teaching_sensor_agent
