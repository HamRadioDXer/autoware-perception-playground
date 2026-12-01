#pragma once

#include <cmath>
#include <string>

#include "sensor_msgs/msg/nav_sat_fix.hpp"
#include "sensor_msgs/msg/nav_sat_status.hpp"

namespace teaching_sensor_agent
{

inline bool gnss_sample_valid(
  const sensor_msgs::msg::NavSatFix & message, const std::string & check_mode)
{
  if (check_mode == "connectivity") {
    // Indoor no-fix and NaN coordinates are legitimate evidence that the
    // receiver/driver link is alive; status is still reported in detail.
    return true;
  }
  return message.status.status >= sensor_msgs::msg::NavSatStatus::STATUS_FIX &&
    std::isfinite(message.latitude) && std::isfinite(message.longitude) &&
    std::isfinite(message.altitude) && message.latitude >= -90.0 && message.latitude <= 90.0 &&
    message.longitude >= -180.0 && message.longitude <= 180.0;
}

}  // namespace teaching_sensor_agent
