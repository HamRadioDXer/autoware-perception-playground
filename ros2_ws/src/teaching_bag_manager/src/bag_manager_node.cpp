#include "teaching_bag_manager/bag_manager_node.hpp"

#include "teaching_bag_manager/dataset_policy.hpp"
#include "teaching_bag_manager/job_contract.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

#include "can_msgs/msg/frame.hpp"
#include "nlohmann/json.hpp"
#include "rclcpp/generic_subscription.hpp"
#include "rclcpp/serialization.hpp"
#include "rclcpp/serialized_message.hpp"
#include "rosbag2_cpp/converter_options.hpp"
#include "rosbag2_cpp/reader.hpp"
#include "rosbag2_cpp/writer.hpp"
#include "rosbag2_storage/storage_options.hpp"
#include "sensor_msgs/msg/image.hpp"
#include "sensor_msgs/msg/imu.hpp"
#include "sensor_msgs/msg/nav_sat_fix.hpp"
#include "sensor_msgs/msg/point_cloud2.hpp"
#include "teaching_interfaces/msg/capture_status.hpp"
#include "teaching_interfaces/srv/get_capture_status.hpp"
#include "teaching_interfaces/srv/start_capture.hpp"
#include "teaching_interfaces/srv/stop_capture.hpp"
#include "tf2_msgs/msg/tf_message.hpp"

using namespace std::chrono_literals;

namespace teaching_bag_manager
{
namespace
{

using CaptureStatus = teaching_interfaces::msg::CaptureStatus;
namespace fs = std::filesystem;
using Json = nlohmann::json;

struct TopicValidation
{
  uint64_t messages{0U};
  bool sample_valid{false};
};

struct BagValidation
{
  bool readable{false};
  double duration_sec{0.0};
  std::map<std::string, TopicValidation> topics;
  std::string error;
};

std::string state_name(uint8_t state)
{
  switch (state) {
    case CaptureStatus::STATE_IDLE: return "IDLE";
    case CaptureStatus::STATE_RECORDING: return "RECORDING";
    case CaptureStatus::STATE_STOPPING: return "STOPPING";
    case CaptureStatus::STATE_COMPLETED: return "COMPLETED";
    case CaptureStatus::STATE_FAILED: return "FAILED";
    case CaptureStatus::STATE_INTERRUPTED: return "INTERRUPTED";
    default: return "UNKNOWN";
  }
}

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
      default: output << c; break;
    }
  }
  return output.str();
}

uint64_t directory_size(const fs::path & directory)
{
  uint64_t total = 0U;
  std::error_code error;
  if (!fs::exists(directory, error)) {
    return 0U;
  }
  for (fs::recursive_directory_iterator iterator(
      directory, fs::directory_options::skip_permission_denied, error), end;
    iterator != end && !error; iterator.increment(error))
  {
    if (iterator->is_regular_file(error)) {
      total += iterator->file_size(error);
      error.clear();
    }
  }
  return total;
}

builtin_interfaces::msg::Time time_from_ns(int64_t nanoseconds)
{
  builtin_interfaces::msg::Time result;
  if (nanoseconds > 0) {
    result.sec = static_cast<int32_t>(nanoseconds / 1000000000LL);
    result.nanosec = static_cast<uint32_t>(nanoseconds % 1000000000LL);
  }
  return result;
}

std::string read_text(const fs::path & path)
{
  std::ifstream input(path);
  std::ostringstream contents;
  contents << input.rdbuf();
  return contents.str();
}

template<typename MessageT, typename PredicateT>
bool deserialize_and_check(
  const std::shared_ptr<rosbag2_storage::SerializedBagMessage> & bag_message,
  PredicateT predicate)
{
  try {
    rclcpp::SerializedMessage serialized(*bag_message->serialized_data);
    rclcpp::Serialization<MessageT> serialization;
    MessageT message;
    serialization.deserialize_message(&serialized, &message);
    return predicate(message);
  } catch (const std::exception &) {
    return false;
  }
}

bool sample_is_valid(
  const std::string & type,
  const std::shared_ptr<rosbag2_storage::SerializedBagMessage> & message)
{
  if (!message || !message->serialized_data || message->serialized_data->buffer_length == 0U) {
    return false;
  }
  if (type == "sensor_msgs/msg/Image") {
    return deserialize_and_check<sensor_msgs::msg::Image>(message, [](const auto & value) {
      return value.width > 0U && value.height > 0U && value.step > 0U && !value.data.empty();
    });
  }
  if (type == "sensor_msgs/msg/PointCloud2") {
    return deserialize_and_check<sensor_msgs::msg::PointCloud2>(message, [](const auto & value) {
      return value.width > 0U && value.height > 0U && value.point_step > 0U && !value.data.empty();
    });
  }
  if (type == "sensor_msgs/msg/Imu") {
    return deserialize_and_check<sensor_msgs::msg::Imu>(message, [](const auto & value) {
      return std::isfinite(value.angular_velocity.x) &&
             std::isfinite(value.angular_velocity.y) &&
             std::isfinite(value.angular_velocity.z) &&
             std::isfinite(value.linear_acceleration.x) &&
             std::isfinite(value.linear_acceleration.y) &&
             std::isfinite(value.linear_acceleration.z);
    });
  }
  if (type == "sensor_msgs/msg/NavSatFix") {
    // Indoor receivers may legitimately publish NO_FIX/NaN coordinates; a
    // successfully deserialized NavSatFix is valid connectivity evidence.
    return deserialize_and_check<sensor_msgs::msg::NavSatFix>(message, [](const auto &) {
      return true;
    });
  }
  if (type == "can_msgs/msg/Frame") {
    return deserialize_and_check<can_msgs::msg::Frame>(message, [](const auto & value) {
      return value.dlc <= 8U;
    });
  }
  if (type == "tf2_msgs/msg/TFMessage") {
    return deserialize_and_check<tf2_msgs::msg::TFMessage>(message, [](const auto & value) {
      return !value.transforms.empty();
    });
  }
  return true;
}

}  // namespace

class BagManagerNode::Impl
{
public:
  explicit Impl(BagManagerNode & node) : node_(node)
  {
    const auto root_parameter = node_.declare_parameter(
      "root_directory", "/tmp/autonomous_teaching_platform/datasets");
    if (!fs::path(root_parameter).is_absolute()) {
      throw std::invalid_argument("root_directory must be an absolute operator-controlled path");
    }
    fs::create_directories(root_parameter);
    root_directory_ = fs::weakly_canonical(root_parameter);
    topics_ = node_.declare_parameter<std::vector<std::string>>(
      "fixed_topics", {"/camera0/image_raw", "/camera1/image_raw", "/camera2/image_raw",
        "/camera3/image_raw", "/camera4/image_raw", "/camera5/image_raw",
        "/sensing/lidar/top/concatenated/pointcloud", "/sensing/imu/imu_data", "/rtk_nav_fix_data",
        "/from_can_bus", "/tf", "/tf_static"});
    topic_types_ = node_.declare_parameter<std::vector<std::string>>(
      "fixed_topic_types", {"sensor_msgs/msg/Image", "sensor_msgs/msg/Image",
        "sensor_msgs/msg/Image", "sensor_msgs/msg/Image", "sensor_msgs/msg/Image",
        "sensor_msgs/msg/Image", "sensor_msgs/msg/PointCloud2", "sensor_msgs/msg/Imu",
        "sensor_msgs/msg/NavSatFix", "can_msgs/msg/Frame", "tf2_msgs/msg/TFMessage",
        "tf2_msgs/msg/TFMessage"});
    default_duration_sec_ = static_cast<uint32_t>(std::max<int64_t>(
        1, node_.declare_parameter("default_duration_sec", 10)));
    max_duration_sec_ = static_cast<uint32_t>(std::max<int64_t>(
        default_duration_sec_, node_.declare_parameter("max_duration_sec", 300)));
    max_bagfile_size_ = static_cast<uint64_t>(std::max<int64_t>(
        0, node_.declare_parameter("max_bagfile_size", 0)));
    max_cache_size_ = static_cast<uint64_t>(std::max<int64_t>(
        0, node_.declare_parameter("max_cache_size", 104857600)));
    const auto job_root_parameter = node_.declare_parameter(
      "job_root", std::string("/tmp/teaching_bag_manager"));
    const auto allowed_output_parameter = node_.declare_parameter(
      "allowed_output_root", root_directory_.string());
    if (!fs::path(job_root_parameter).is_absolute() ||
      !fs::path(allowed_output_parameter).is_absolute())
    {
      throw std::invalid_argument("job_root and allowed_output_root must be absolute paths");
    }
    fs::create_directories(job_root_parameter);
    fs::create_directories(allowed_output_parameter);
    job_root_ = fs::weakly_canonical(job_root_parameter);
    requests_directory_ = job_root_ / "requests";
    results_directory_ = job_root_ / "results";
    fs::create_directories(requests_directory_);
    fs::create_directories(results_directory_);
    allowed_output_root_ = fs::weakly_canonical(allowed_output_parameter);
    const auto allowed_durations = node_.declare_parameter<std::vector<int64_t>>(
      "allowed_durations_sec", {10, 15, 20, 30});
    for (const auto duration : allowed_durations) {
      if (duration <= 0 || duration > static_cast<int64_t>(max_duration_sec_)) {
        throw std::invalid_argument("allowed_durations_sec must be within 1..max_duration_sec");
      }
      allowed_durations_sec_.push_back(static_cast<uint32_t>(duration));
    }
    if (allowed_durations_sec_.empty()) {
      throw std::invalid_argument("allowed_durations_sec cannot be empty");
    }
    validate_fixed_topics();
    scan_recovery_state();

    status_.state = CaptureStatus::STATE_IDLE;
    status_.state_name = state_name(status_.state);
    status_.storage_id = "mcap";
    status_.topics = topics_;
    status_.message_counts.assign(topics_.size(), 0U);
    status_.recovery_info = recovery_info_;
    status_.updated_at = time_from_ns(node_.now().nanoseconds());
    startup_time_ = fs::file_time_type::clock::now();
    recover_orphaned_job_requests();

    status_publisher_ = node_.create_publisher<CaptureStatus>(
      "/teaching/capture/status", rclcpp::QoS(1).reliable().transient_local());
    start_service_ = node_.create_service<teaching_interfaces::srv::StartCapture>(
      "/teaching/capture/start",
      [this](
        const teaching_interfaces::srv::StartCapture::Request::SharedPtr request,
        teaching_interfaces::srv::StartCapture::Response::SharedPtr response)
      {handle_start(*request, *response);});
    stop_service_ = node_.create_service<teaching_interfaces::srv::StopCapture>(
      "/teaching/capture/stop",
      [this](
        const teaching_interfaces::srv::StopCapture::Request::SharedPtr,
        teaching_interfaces::srv::StopCapture::Response::SharedPtr response)
      {handle_stop(*response);});
    get_status_service_ = node_.create_service<teaching_interfaces::srv::GetCaptureStatus>(
      "/teaching/capture/status/get",
      [this](
        const teaching_interfaces::srv::GetCaptureStatus::Request::SharedPtr,
        teaching_interfaces::srv::GetCaptureStatus::Response::SharedPtr response)
      {response->status = snapshot_status();});
    timer_ = node_.create_wall_timer(250ms, [this]() {on_timer();});
    status_publisher_->publish(status_);
    RCLCPP_INFO(
      node_.get_logger(), "controlled MCAP manager ready: %zu fixed topics, root=%s",
      topics_.size(), root_directory_.c_str());
  }

  ~Impl()
  {
    stop_capture(false, "process shutdown interrupted active capture");
  }

private:
  void validate_fixed_topics() const
  {
    if (topics_.empty() || topics_.size() != topic_types_.size()) {
      throw std::invalid_argument("fixed_topics and fixed_topic_types must have equal non-zero size");
    }
    std::set<std::string> unique_topics;
    for (std::size_t index = 0; index < topics_.size(); ++index) {
      if (topics_[index].empty() || topics_[index].front() != '/' || topic_types_[index].empty() ||
        !unique_topics.insert(topics_[index]).second)
      {
        throw std::invalid_argument("fixed topics must be unique absolute ROS names with known types");
      }
    }
  }

  void scan_recovery_state()
  {
    std::vector<std::string> interrupted;
    std::error_code error;
    for (fs::recursive_directory_iterator iterator(
        root_directory_, fs::directory_options::skip_permission_denied, error), end;
      iterator != end && !error; iterator.increment(error))
    {
      if (!iterator->is_regular_file(error) ||
        iterator->path().filename() != "capture_state.json")
      {
        continue;
      }
      const auto state_file = iterator->path();
      const auto contents = read_text(state_file);
      if (contents.find("\"state\":\"RECORDING\"") != std::string::npos ||
        contents.find("\"state\":\"STOPPING\"") != std::string::npos)
      {
        interrupted.push_back(state_file.parent_path().string());
        write_recovered_state_file(
          state_file.parent_path(), "recovered after unclean process exit");
      }
    }
    std::ostringstream recovery;
    recovery << "{\"interrupted_datasets\":[";
    for (std::size_t index = 0; index < interrupted.size(); ++index) {
      if (index > 0U) {
        recovery << ',';
      }
      recovery << '"' << json_escape(interrupted[index]) << '"';
    }
    recovery << "]}";
    recovery_info_ = recovery.str();
  }

  void write_state_file(
    const fs::path & capture_path, const std::string & state, const std::string & error_message) const
  {
    if (!fs::exists(capture_path)) {
      return;
    }
    const auto final_path = capture_path / "capture_state.json";
    const auto temporary_path = capture_path / "capture_state.json.tmp";
    {
      std::ofstream output(temporary_path, std::ios::trunc);
      output << "{\n"
             << "  \"state\":\"" << json_escape(state) << "\",\n"
             << "  \"dataset_name\":\"" << json_escape(status_.dataset_name) << "\",\n"
             << "  \"capture_id\":\"" << json_escape(status_.capture_id) << "\",\n"
             << "  \"storage_id\":\"mcap\",\n"
             << "  \"error\":\"" << json_escape(error_message) << "\"\n"
             << "}\n";
      output.flush();
      if (!output) {
        throw std::runtime_error("failed writing capture recovery state");
      }
    }
    std::error_code error;
    fs::rename(temporary_path, final_path, error);
    if (error) {
      fs::remove(final_path, error);
      error.clear();
      fs::rename(temporary_path, final_path, error);
    }
    if (error) {
      throw std::runtime_error("failed committing capture recovery state: " + error.message());
    }
  }

  void write_recovered_state_file(
    const fs::path & capture_path, const std::string & error_message) const
  {
    const auto final_path = capture_path / "capture_state.json";
    std::string error;
    const Json state = {
      {"state", "INTERRUPTED"}, {"dataset_name", capture_path.filename().string()},
      {"capture_id", ""}, {"storage_id", "mcap"}, {"error", error_message}};
    if (!atomic_write_json(final_path, state.dump(2) + "\n", error)) {
      throw std::runtime_error("failed committing recovered capture state: " + error);
    }
  }

  bool commit_job_result(const std::string & job_id, const Json & result) const
  {
    std::string error;
    const auto path = results_directory_ / (job_id + ".result.json");
    if (!atomic_write_json(path, result.dump(2) + "\n", error)) {
      RCLCPP_ERROR(
        node_.get_logger(), "failed writing result contract for %s: %s", job_id.c_str(),
        error.c_str());
      return false;
    }
    return true;
  }

  void write_job_failure(
    const std::string & job_id, const fs::path & output_path, const std::string & error) const
  {
    Json result = {
      {"schema_version", 1}, {"job_id", job_id}, {"status", "FAILED"},
      {"output_path", output_path.string()}, {"actual_duration_sec", 0.0}, {"error", error},
      {"validation", {
          {"readable", false}, {"duration_sec", 0.0}, {"topics", Json::object()}}}};
    (void)commit_job_result(job_id, result);
  }

  void write_active_job_result_locked(
    const std::string & state, const BagValidation * validation, const std::string & error) const
  {
    if (!active_file_contract_ || active_job_id_.empty()) {
      return;
    }
    Json topics = Json::object();
    if (validation != nullptr) {
      for (const auto & [topic, item] : validation->topics) {
        topics[topic] = {{"messages", item.messages}, {"sample_valid", item.sample_valid}};
      }
    } else {
      for (std::size_t index = 0; index < topics_.size(); ++index) {
        topics[topics_[index]] = {
          {"messages", status_.message_counts[index]}, {"sample_valid", false}};
      }
    }
    Json result = {
      {"schema_version", 1}, {"job_id", active_job_id_}, {"status", state},
      {"output_path", status_.output_path}, {"requested_duration_sec", status_.requested_duration_sec},
      {"actual_duration_sec", status_.elapsed_sec}, {"progress_percent", status_.progress_percent},
      {"error", error}, {"validation", {
          {"readable", validation != nullptr && validation->readable},
          {"duration_sec", validation != nullptr ? validation->duration_sec : status_.elapsed_sec},
          {"topics", std::move(topics)}}}};
    (void)commit_job_result(active_job_id_, result);
  }

  void recover_orphaned_job_requests()
  {
    std::error_code filesystem_error;
    for (const auto & entry : fs::directory_iterator(requests_directory_, filesystem_error)) {
      if (filesystem_error || !entry.is_regular_file()) {
        continue;
      }
      const auto filename = entry.path().filename().string();
      constexpr const char suffix[] = ".request.json";
      if (filename.size() <= sizeof(suffix) - 1U ||
        filename.compare(filename.size() - (sizeof(suffix) - 1U), sizeof(suffix) - 1U, suffix) != 0)
      {
        continue;
      }
      const auto job_id = filename.substr(0U, filename.size() - (sizeof(suffix) - 1U));
      const auto result_path = results_directory_ / (job_id + ".result.json");
      bool recovery_required = !fs::exists(result_path);
      if (!recovery_required) {
        try {
          const auto existing = Json::parse(read_text(result_path));
          const auto state = existing.value("status", std::string{});
          recovery_required = state == "PENDING" || state == "RUNNING" || state.empty();
        } catch (const std::exception &) {
          recovery_required = true;
        }
      }
      if (!recovery_required) {
        continue;
      }
      const auto request_time = fs::last_write_time(entry.path(), filesystem_error);
      if (!filesystem_error && request_time >= startup_time_) {
        // A request created concurrently with node startup is new work, not a
        // stale process-owned job. It will be picked up by poll_job_requests().
        continue;
      }
      filesystem_error.clear();
      fs::path output_path;
      try {
        const auto request = Json::parse(read_text(entry.path()));
        if (request.contains("output_path") && request["output_path"].is_string()) {
          output_path = request["output_path"].get<std::string>();
        }
      } catch (const std::exception &) {
      }
      write_job_failure(
        job_id, output_path,
        "RECOVERY_REQUIRED: manager restarted with a request whose active state was unknown");
    }
  }

  void poll_job_requests()
  {
    std::vector<fs::path> requests;
    std::error_code filesystem_error;
    for (const auto & entry : fs::directory_iterator(requests_directory_, filesystem_error)) {
      if (!filesystem_error && entry.is_regular_file()) {
        requests.push_back(entry.path());
      }
    }
    std::sort(requests.begin(), requests.end());
    constexpr const char suffix[] = ".request.json";
    for (const auto & request_path : requests) {
      const auto filename = request_path.filename().string();
      if (filename.size() <= sizeof(suffix) - 1U ||
        filename.compare(filename.size() - (sizeof(suffix) - 1U), sizeof(suffix) - 1U, suffix) != 0)
      {
        continue;
      }
      const auto job_id = filename.substr(0U, filename.size() - (sizeof(suffix) - 1U));
      if (fs::exists(results_directory_ / (job_id + ".result.json"))) {
        continue;
      }
      fs::path output_path;
      uint32_t duration = 0U;
      std::string error;
      JobRequest request;
      if (!parse_job_request(
          read_text(request_path), job_id, topics_, allowed_durations_sec_, max_duration_sec_,
          allowed_output_root_, request, error))
      {
        write_job_failure(job_id, output_path, "REQUEST_REJECTED: " + error);
        return;
      }
      output_path = request.output_path;
      duration = request.duration_sec;
      if (fs::exists(output_path)) {
        write_job_failure(job_id, output_path, "OUTPUT_ALREADY_EXISTS");
        return;
      }
      const auto dataset_name = output_path.filename().string();
      if (!start_capture(dataset_name, duration, output_path, job_id, true, error)) {
        // start_capture writes the authoritative FAILED result for file jobs.
        RCLCPP_ERROR(
          node_.get_logger(), "file-contract job %s failed to start: %s", job_id.c_str(),
          error.c_str());
      }
      return;
    }
  }

  void handle_start(
    const teaching_interfaces::srv::StartCapture::Request & request,
    teaching_interfaces::srv::StartCapture::Response & response)
  {
    if (!is_valid_dataset_name(request.dataset_name)) {
      response.message = "dataset_name must match [A-Za-z0-9][A-Za-z0-9_-]{0,63}";
      return;
    }
    const uint32_t duration = request.duration_sec == 0U ? default_duration_sec_ : request.duration_sec;
    if (duration == 0U || duration > max_duration_sec_) {
      response.message = "duration exceeds configured range 1.." + std::to_string(max_duration_sec_);
      return;
    }
    if (std::find(allowed_durations_sec_.begin(), allowed_durations_sec_.end(), duration) ==
      allowed_durations_sec_.end())
    {
      response.message = "duration is not in the configured allowed_durations_sec set";
      return;
    }

    const auto output_path = (root_directory_ / request.dataset_name).lexically_normal();
    if (output_path.parent_path() != root_directory_ || fs::exists(output_path)) {
      response.message = "dataset already exists or resolves outside the configured root";
      return;
    }
    std::string error;
    if (!start_capture(
        request.dataset_name, duration, output_path,
        request.dataset_name + "-" + std::to_string(node_.now().nanoseconds()), false, error))
    {
      response.message = error;
      return;
    }
    const auto snapshot = snapshot_status();
    response.accepted = true;
    response.capture_id = snapshot.capture_id;
    response.output_path = snapshot.output_path;
    response.message = "controlled fixed-topic MCAP capture started";
  }

  bool start_capture(
    const std::string & dataset_name, uint32_t duration, const fs::path & output_path,
    const std::string & capture_id, bool from_file_contract, std::string & error)
  {
    std::lock_guard<std::mutex> lock(mutex_);
    if (status_.state == CaptureStatus::STATE_RECORDING ||
      status_.state == CaptureStatus::STATE_STOPPING)
    {
      error = "another controlled capture is already active";
      return false;
    }
    if (fs::exists(output_path)) {
      error = "capture output already exists";
      return false;
    }
    try {
      auto writer = std::make_unique<rosbag2_cpp::Writer>();
      rosbag2_storage::StorageOptions storage_options;
      storage_options.uri = output_path.string();
      storage_options.storage_id = "mcap";
      storage_options.max_bagfile_size = max_bagfile_size_;
      storage_options.max_cache_size = max_cache_size_;
      rosbag2_cpp::ConverterOptions converter_options{"cdr", "cdr"};
      writer->open(storage_options, converter_options);

      writer_ = std::move(writer);
      capture_path_ = output_path;
      status_ = CaptureStatus();
      status_.state = CaptureStatus::STATE_RECORDING;
      status_.state_name = state_name(status_.state);
      status_.capture_id = capture_id;
      status_.dataset_name = dataset_name;
      status_.output_path = output_path.string();
      status_.storage_id = "mcap";
      status_.started_at = time_from_ns(node_.now().nanoseconds());
      status_.updated_at = status_.started_at;
      status_.requested_duration_sec = duration;
      status_.topics = topics_;
      status_.message_counts.assign(topics_.size(), 0U);
      status_.recovery_info = recovery_info_;
      started_steady_ = std::chrono::steady_clock::now();
      active_file_contract_ = from_file_contract;
      active_job_id_ = from_file_contract ? capture_id : "";

      subscriptions_.clear();
      subscriptions_.reserve(topics_.size());
      for (std::size_t index = 0; index < topics_.size(); ++index) {
        const auto topic = topics_[index];
        const auto type = topic_types_[index];
        const auto qos = topic == "/tf_static" ?
          rclcpp::QoS(1).reliable().transient_local() : rclcpp::SensorDataQoS();
        subscriptions_.push_back(node_.create_generic_subscription(
            topic, type, qos,
            [this, index, topic, type](std::shared_ptr<rclcpp::SerializedMessage> message) {
              on_message(index, topic, type, std::move(message));
            }));
      }
      write_state_file(capture_path_, "RECORDING", "");
      status_publisher_->publish(status_);
      if (active_file_contract_) {
        write_active_job_result_locked("RUNNING", nullptr, "");
      }
      return true;
    } catch (const std::exception & exception) {
      subscriptions_.clear();
      writer_.reset();
      status_.state = CaptureStatus::STATE_FAILED;
      status_.state_name = state_name(status_.state);
      status_.error_message = exception.what();
      error = std::string("failed to start MCAP capture: ") + exception.what();
      if (!capture_path_.empty() && fs::exists(capture_path_)) {
        try {
          write_state_file(capture_path_, "FAILED", status_.error_message);
        } catch (const std::exception &) {
        }
      }
      if (from_file_contract) {
        write_job_failure(capture_id, output_path, "START_FAILED: " + error);
      }
      active_file_contract_ = false;
      active_job_id_.clear();
      return false;
    }
  }

  void on_message(
    std::size_t index, const std::string & topic, const std::string & type,
    std::shared_ptr<rclcpp::SerializedMessage> message)
  {
    std::string failure;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      if (status_.state != CaptureStatus::STATE_RECORDING || !writer_) {
        return;
      }
      try {
        writer_->write(std::move(message), topic, type, node_.now());
        ++status_.message_counts[index];
        ++status_.total_messages;
      } catch (const std::exception & exception) {
        failure = std::string("rosbag write failed: ") + exception.what();
      }
    }
    if (!failure.empty()) {
      stop_capture(false, failure);
    }
  }

  void handle_stop(teaching_interfaces::srv::StopCapture::Response & response)
  {
    {
      std::lock_guard<std::mutex> lock(mutex_);
      if (status_.state == CaptureStatus::STATE_COMPLETED) {
        response.success = true;
        response.status = status_;
        response.message = "capture was already stopped";
        return;
      }
      if (status_.state != CaptureStatus::STATE_RECORDING) {
        response.success = false;
        response.status = status_;
        response.message = "no active capture";
        return;
      }
    }
    stop_capture(true, "");
    response.status = snapshot_status();
    response.success = response.status.state == CaptureStatus::STATE_COMPLETED;
    response.message = response.success ? "capture stopped and metadata finalized" :
      response.status.error_message;
  }

  void stop_capture(bool completed, const std::string & reason)
  {
    fs::path path;
    BagValidation validation;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      if (status_.state != CaptureStatus::STATE_RECORDING &&
        status_.state != CaptureStatus::STATE_STOPPING)
      {
        return;
      }
      status_.state = CaptureStatus::STATE_STOPPING;
      status_.state_name = state_name(status_.state);
      subscriptions_.clear();
      path = capture_path_;
      try {
        if (writer_) {
          writer_->close();
        }
        writer_.reset();
        status_.state = completed ? CaptureStatus::STATE_COMPLETED : CaptureStatus::STATE_FAILED;
        status_.error_message = reason;
      } catch (const std::exception & exception) {
        writer_.reset();
        status_.state = CaptureStatus::STATE_FAILED;
        status_.error_message = std::string("failed finalizing bag: ") + exception.what();
      }
      status_.state_name = state_name(status_.state);
      update_progress_locked();
      status_.bytes_written = directory_size(path);
      if (status_.state == CaptureStatus::STATE_COMPLETED) {
        validation = validate_bag(path);
        if (!validation.readable) {
          status_.state = CaptureStatus::STATE_FAILED;
          status_.state_name = state_name(status_.state);
          status_.error_message = "bag validation reader failed: " + validation.error;
        }
      }
      try {
        write_state_file(path, status_.state_name, status_.error_message);
      } catch (const std::exception & exception) {
        status_.state = CaptureStatus::STATE_FAILED;
        status_.state_name = state_name(status_.state);
        status_.error_message = exception.what();
      }
      if (active_file_contract_) {
        write_active_job_result_locked(
          status_.state == CaptureStatus::STATE_COMPLETED ? "COMPLETED" : "FAILED",
          &validation, status_.error_message);
      }
      active_file_contract_ = false;
      active_job_id_.clear();
      status_publisher_->publish(status_);
    }
  }

  BagValidation validate_bag(const fs::path & path) const
  {
    BagValidation result;
    for (const auto & topic : topics_) {
      result.topics.emplace(topic, TopicValidation{});
    }
    try {
      rosbag2_cpp::Reader reader;
      rosbag2_storage::StorageOptions storage_options;
      storage_options.uri = path.string();
      storage_options.storage_id = "mcap";
      reader.open(storage_options, rosbag2_cpp::ConverterOptions{"cdr", "cdr"});
      const auto & metadata = reader.get_metadata();
      result.duration_sec = std::chrono::duration<double>(metadata.duration).count();
      for (const auto & information : metadata.topics_with_message_count) {
        auto found = result.topics.find(information.topic_metadata.name);
        if (found != result.topics.end()) {
          found->second.messages = information.message_count;
        }
      }
      std::map<std::string, std::string> types;
      for (std::size_t index = 0; index < topics_.size(); ++index) {
        types.emplace(topics_[index], topic_types_[index]);
      }
      while (reader.has_next()) {
        auto message = reader.read_next();
        const auto topic = result.topics.find(message->topic_name);
        if (topic == result.topics.end() || topic->second.sample_valid) {
          continue;
        }
        topic->second.sample_valid = sample_is_valid(types.at(message->topic_name), message);
      }
      reader.close();
      result.readable = true;
    } catch (const std::exception & exception) {
      result.error = exception.what();
    }
    return result;
  }

  void update_progress_locked()
  {
    if (status_.state == CaptureStatus::STATE_IDLE) {
      return;
    }
    status_.elapsed_sec = std::chrono::duration<double>(
      std::chrono::steady_clock::now() - started_steady_).count();
    if (status_.requested_duration_sec > 0.0) {
      status_.progress_percent = static_cast<float>(std::clamp(
          status_.elapsed_sec * 100.0 / status_.requested_duration_sec, 0.0, 100.0));
    }
    status_.updated_at = time_from_ns(node_.now().nanoseconds());
  }

  CaptureStatus snapshot_status()
  {
    std::lock_guard<std::mutex> lock(mutex_);
    update_progress_locked();
    if (!capture_path_.empty()) {
      status_.bytes_written = directory_size(capture_path_);
    }
    return status_;
  }

  void on_timer()
  {
    bool should_stop = false;
    CaptureStatus snapshot;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      update_progress_locked();
      if (!capture_path_.empty()) {
        status_.bytes_written = directory_size(capture_path_);
      }
      should_stop = status_.state == CaptureStatus::STATE_RECORDING &&
        status_.elapsed_sec >= status_.requested_duration_sec;
      if (active_file_contract_ && status_.state == CaptureStatus::STATE_RECORDING) {
        write_active_job_result_locked("RUNNING", nullptr, "");
      }
      snapshot = status_;
    }
    status_publisher_->publish(snapshot);
    if (should_stop) {
      stop_capture(true, "");
    } else if (snapshot.state != CaptureStatus::STATE_RECORDING &&
      snapshot.state != CaptureStatus::STATE_STOPPING)
    {
      poll_job_requests();
    }
  }

  BagManagerNode & node_;
  fs::path root_directory_;
  fs::path allowed_output_root_;
  fs::path job_root_;
  fs::path requests_directory_;
  fs::path results_directory_;
  fs::path capture_path_;
  std::vector<std::string> topics_;
  std::vector<std::string> topic_types_;
  std::vector<uint32_t> allowed_durations_sec_;
  uint32_t default_duration_sec_{10U};
  uint32_t max_duration_sec_{300U};
  uint64_t max_bagfile_size_{0U};
  uint64_t max_cache_size_{104857600U};
  std::string recovery_info_;
  fs::file_time_type startup_time_{};
  bool active_file_contract_{false};
  std::string active_job_id_;
  std::chrono::steady_clock::time_point started_steady_{};
  std::mutex mutex_;
  CaptureStatus status_;
  std::unique_ptr<rosbag2_cpp::Writer> writer_;
  std::vector<std::shared_ptr<rclcpp::GenericSubscription>> subscriptions_;
  rclcpp::Publisher<CaptureStatus>::SharedPtr status_publisher_;
  rclcpp::Service<teaching_interfaces::srv::StartCapture>::SharedPtr start_service_;
  rclcpp::Service<teaching_interfaces::srv::StopCapture>::SharedPtr stop_service_;
  rclcpp::Service<teaching_interfaces::srv::GetCaptureStatus>::SharedPtr get_status_service_;
  rclcpp::TimerBase::SharedPtr timer_;
};

BagManagerNode::BagManagerNode(const rclcpp::NodeOptions & options)
: Node("teaching_bag_manager", options), impl_(std::make_unique<Impl>(*this))
{
}

BagManagerNode::~BagManagerNode() = default;

}  // namespace teaching_bag_manager
