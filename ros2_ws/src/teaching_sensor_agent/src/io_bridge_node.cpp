// Hardware adapter only. Experiment monitoring consumes its ROS 2 publications.
#include "teaching_sensor_agent/auxiliary_checks.hpp"
#include <arpa/inet.h>
#include <ifaddrs.h>
#include <linux/can.h>
#include <linux/can/raw.h>
#include <net/if.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>
#include <algorithm>
#include <chrono>
#include <cstring>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <vector>
#include "rclcpp/rclcpp.hpp"
#include "can_msgs/msg/frame.hpp"
#include "diagnostic_msgs/msg/diagnostic_array.hpp"

using namespace std::chrono_literals;
namespace teaching_sensor_agent
{
AuxiliaryCheck probe_network_interface(const AuxiliaryCheck & config)
{
  AuxiliaryCheck result = config;
  const auto index = if_nametoindex(config.id.c_str());
  if (index == 0U) {
    result.detail = "interface not found";
    return result;
  }
  ifaddrs * interfaces = nullptr;
  if (::getifaddrs(&interfaces) != 0) {
    result.detail = "getifaddrs failed: " + std::string(std::strerror(errno));
    return result;
  }
  bool up = false;
  bool address_match = config.expected.empty();
  std::vector<std::string> addresses;
  const auto expected = address_without_prefix(config.expected);
  for (auto * item = interfaces; item != nullptr; item = item->ifa_next) {
    if (item->ifa_name == nullptr || config.id != item->ifa_name) {
      continue;
    }
    up = up || ((item->ifa_flags & IFF_UP) != 0U);
    if (item->ifa_addr == nullptr) {
      continue;
    }
    char buffer[INET6_ADDRSTRLEN]{};
    const void * source = nullptr;
    if (item->ifa_addr->sa_family == AF_INET) {
      source = &reinterpret_cast<sockaddr_in *>(item->ifa_addr)->sin_addr;
    } else if (item->ifa_addr->sa_family == AF_INET6) {
      source = &reinterpret_cast<sockaddr_in6 *>(item->ifa_addr)->sin6_addr;
    }
    if (source != nullptr && ::inet_ntop(item->ifa_addr->sa_family, source, buffer, sizeof(buffer))) {
      addresses.emplace_back(buffer);
      address_match = address_match || expected == buffer;
    }
  }
  ::freeifaddrs(interfaces);
  result.pass = up && address_match;
  std::ostringstream detail;
  detail << "index=" << index << " up=" << (up ? "true" : "false")
         << " expected_ip=" << config.expected << " addresses=[";
  for (std::size_t i = 0; i < addresses.size(); ++i) {
    detail << (i == 0U ? "" : ",") << addresses[i];
  }
  detail << ']';
  result.detail = detail.str();
  return result;
}

class IoBridgeNode : public rclcpp::Node
{
public:
  IoBridgeNode() : Node("teaching_io_bridge")
  {
    can_enabled_ = declare_parameter("can_enabled", true);
    can_interface_ = declare_parameter("can_interface", "can0");
    const auto can_topic = declare_parameter("can_topic", "/from_can_bus");
    can_frame_id_ = declare_parameter("can_frame_id", "can0");
    const auto network = declare_parameter<std::vector<std::string>>("network_interfaces", {"enP1p1s0"});
    const auto ips = declare_parameter<std::vector<std::string>>("network_expected_ips", {"192.168.10.10/24"});
    const auto network_names = declare_parameter<std::vector<std::string>>("network_diagnostic_names", {"network/enP1p1s0"});
    const auto serial = declare_parameter<std::vector<std::string>>("serial_devices", {"/dev/ttyTHS1"});
    const auto serial_names = declare_parameter<std::vector<std::string>>("serial_diagnostic_names", {"serial/ttyTHS1"});
    if (network.size() != ips.size() || network.size() != network_names.size() || serial.size() != serial_names.size()) {
      throw std::invalid_argument("I/O driver configuration array sizes differ");
    }
    for (std::size_t i=0; i<network.size(); ++i) {
      network_.push_back({network[i], ips[i], true, false, {}, "UNKNOWN", {}, network_names[i]});
    }
    for (std::size_t i=0; i<serial.size(); ++i) {
      serial_.push_back({serial[i], "stat_only", true, false, {}, "UNKNOWN", {}, serial_names[i]});
    }
    diagnostics_ = create_publisher<diagnostic_msgs::msg::DiagnosticArray>(
      declare_parameter("diagnostics_topic", "/teaching/diagnostics/interfaces"), rclcpp::QoS(10));
    diagnostic_timer_ = create_wall_timer(500ms, [this]() {publish_diagnostics();});
    if (can_enabled_) {
      can_publisher_ = create_publisher<can_msgs::msg::Frame>(can_topic, rclcpp::SensorDataQoS());
      can_timer_ = create_wall_timer(10ms, [this]() {receive_can();});
      RCLCPP_INFO(get_logger(), "Receive-only CAN bridge %s -> %s", can_interface_.c_str(), can_topic.c_str());
    }
  }
  ~IoBridgeNode() override {close_can();}
private:
  void close_can() {if (can_fd_ >= 0) {::close(can_fd_); can_fd_ = -1;}}
  bool open_can()
  {
    next_retry_ = std::chrono::steady_clock::now() + 2s;
    const auto index = if_nametoindex(can_interface_.c_str());
    if (index == 0U) {return false;}
    can_fd_ = ::socket(PF_CAN, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC, CAN_RAW);
    if (can_fd_ < 0) {return false;}
    sockaddr_can address{};
    address.can_family = AF_CAN;
    address.can_ifindex = static_cast<int>(index);
    if (::bind(can_fd_, reinterpret_cast<sockaddr *>(&address), sizeof(address)) != 0) {
      close_can(); return false;
    }
    return true;
  }
  void receive_can()
  {
    if (can_fd_ < 0 && (std::chrono::steady_clock::now() < next_retry_ || !open_can())) {
      return;
    }
    for (std::size_t i=0; i<256U; ++i) {
      can_frame frame{};
      const auto size = ::recv(can_fd_, &frame, sizeof(frame), MSG_DONTWAIT);
      if (size == static_cast<ssize_t>(sizeof(frame))) {
        can_msgs::msg::Frame message;
        message.header.stamp = now();  // driver receipt time, not a hardware sync stamp
        message.header.frame_id = can_frame_id_;
        message.id = frame.can_id & CAN_EFF_MASK;
        message.is_extended = (frame.can_id & CAN_EFF_FLAG) != 0;
        message.is_rtr = (frame.can_id & CAN_RTR_FLAG) != 0;
        message.is_error = (frame.can_id & CAN_ERR_FLAG) != 0;
        message.dlc = frame.can_dlc;
        std::copy(std::begin(frame.data), std::end(frame.data), message.data.begin());
        can_publisher_->publish(message);
      } else {
        if (size < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
          RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 5000, "CAN receive failed: %s", std::strerror(errno));
          close_can();
        }
        break;
      }
    }
  }
  static diagnostic_msgs::msg::DiagnosticStatus status(const AuxiliaryCheck & config, const AuxiliaryCheck & observed)
  {
    diagnostic_msgs::msg::DiagnosticStatus value;
    value.name = config.diagnostic_name;
    value.hardware_id = config.id;
    value.level = observed.pass ? diagnostic_msgs::msg::DiagnosticStatus::OK : diagnostic_msgs::msg::DiagnosticStatus::ERROR;
    value.message = observed.detail;
    diagnostic_msgs::msg::KeyValue expected;
    expected.key = "expected"; expected.value = config.expected;
    value.values.push_back(expected);
    return value;
  }
  void publish_diagnostics()
  {
    diagnostic_msgs::msg::DiagnosticArray message;
    message.header.stamp = now();
    for (const auto & config : network_) {
      message.status.push_back(status(config, probe_network_interface(config)));
    }
    for (const auto & config : serial_) {
      message.status.push_back(status(config, probe_serial_stat_only(config.id)));
    }
    diagnostics_->publish(message);
  }
  bool can_enabled_{false};
  std::string can_interface_, can_frame_id_;
  int can_fd_{-1};
  std::chrono::steady_clock::time_point next_retry_{};
  std::vector<AuxiliaryCheck> network_, serial_;
  rclcpp::Publisher<can_msgs::msg::Frame>::SharedPtr can_publisher_;
  rclcpp::Publisher<diagnostic_msgs::msg::DiagnosticArray>::SharedPtr diagnostics_;
  rclcpp::TimerBase::SharedPtr can_timer_, diagnostic_timer_;
};
}  // namespace teaching_sensor_agent
int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<teaching_sensor_agent::IoBridgeNode>());
  rclcpp::shutdown();
}
