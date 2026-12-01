#pragma once
#include <chrono>
#include <map>
#include <set>
#include <string>
#include "diagnostic_msgs/msg/diagnostic_array.hpp"
#include "teaching_sensor_agent/interface_status.hpp"

namespace teaching_sensor_agent
{
// Only subscribed diagnostic messages can satisfy an interface check. Linux
// probing is confined to the separate I/O driver, never this consumer.
class InterfaceDiagnostics
{
public:
  using Clock = std::chrono::steady_clock;
  void receive(const diagnostic_msgs::msg::DiagnosticArray & message, Clock::time_point now)
  {
    const int64_t stamp = static_cast<int64_t>(message.header.stamp.sec) * 1000000000LL +
      message.header.stamp.nanosec;
    std::set<std::string> names;
    for (const auto & status : message.status) {
      const bool duplicate = !names.insert(status.name).second;
      entries_[status.name] = {status, stamp, now, duplicate};
    }
  }

  AuxiliaryCheck evaluate(
    const AuxiliaryCheck & config, Clock::time_point now, int64_t ros_now,
    double timeout_ms) const
  {
    auto result = config;
    result.pass = false;
    result.quality = "UNKNOWN";
    const auto found = entries_.find(config.diagnostic_name);
    if (found == entries_.end()) {
      result.detail = "ROS_DIAGNOSTIC_MISSING";
      return result;
    }
    const auto & entry = found->second;
    std::size_t expectation_count = 0;
    bool expectation_matches = false;
    for (const auto & value : entry.status.values) {
      if (value.key == "expected") {
        ++expectation_count;
        expectation_matches = value.value == config.expected;
      }
    }
    result.age_ms = std::chrono::duration<double, std::milli>(now - entry.arrival).count();
    const auto stamp_age_ms = static_cast<double>(ros_now - entry.stamp) / 1e6;
    if (entry.duplicate || entry.status.hardware_id != config.id) {
      result.detail = "ROS_DIAGNOSTIC_IDENTITY_MISMATCH";
    } else if (expectation_count != 1 || !expectation_matches) {
      result.detail = "ROS_DIAGNOSTIC_CONFIG_MISMATCH";
    } else if (entry.stamp <= 0 || stamp_age_ms < -500.0 || stamp_age_ms > timeout_ms ||
      result.age_ms > timeout_ms)
    {
      result.detail = "ROS_DIAGNOSTIC_STALE";
    } else if (entry.status.level > diagnostic_msgs::msg::DiagnosticStatus::ERROR) {
      result.detail = "ROS_DIAGNOSTIC_STALE_OR_INVALID_LEVEL: " + entry.status.message;
    } else {
      result.quality = entry.status.level == diagnostic_msgs::msg::DiagnosticStatus::OK ?
        "PASS" : entry.status.level == diagnostic_msgs::msg::DiagnosticStatus::WARN ?
        "WARNING" : "FAIL";
      result.pass = result.quality == "PASS";
      result.detail = entry.status.message;
      // Keep the driver's observed details in the evidence, including the probe
      // scope (a serial character-device check is not a successful serial read).
      for (const auto & value : entry.status.values) {
        result.detail += "; " + value.key + "=" + value.value;
      }
    }
    return result;
  }
private:
  struct Entry
  {
    diagnostic_msgs::msg::DiagnosticStatus status;
    int64_t stamp;
    Clock::time_point arrival;
    bool duplicate;
  };
  std::map<std::string, Entry> entries_;
};
}  // namespace teaching_sensor_agent
