#include "teaching_sensor_agent/sensor_validity.hpp"

#include <limits>

#include <gtest/gtest.h>

TEST(SensorValidity, ConnectivityModeAcceptsIndoorNoFix)
{
  sensor_msgs::msg::NavSatFix fix;
  fix.status.status = sensor_msgs::msg::NavSatStatus::STATUS_NO_FIX;
  fix.latitude = std::numeric_limits<double>::quiet_NaN();
  fix.longitude = std::numeric_limits<double>::quiet_NaN();
  fix.altitude = std::numeric_limits<double>::quiet_NaN();
  EXPECT_TRUE(teaching_sensor_agent::gnss_sample_valid(fix, "connectivity"));
}

TEST(SensorValidity, FixModeRequiresFiniteFix)
{
  sensor_msgs::msg::NavSatFix fix;
  fix.status.status = sensor_msgs::msg::NavSatStatus::STATUS_NO_FIX;
  EXPECT_FALSE(teaching_sensor_agent::gnss_sample_valid(fix, "fix"));
  fix.status.status = sensor_msgs::msg::NavSatStatus::STATUS_FIX;
  fix.latitude = 31.2;
  fix.longitude = 121.4;
  fix.altitude = 5.0;
  EXPECT_TRUE(teaching_sensor_agent::gnss_sample_valid(fix, "fix"));
}
