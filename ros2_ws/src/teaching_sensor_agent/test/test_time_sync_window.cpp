#include "teaching_sensor_agent/time_sync_window.hpp"

#include <map>
#include <string>
#include <vector>

#include <gtest/gtest.h>

TEST(TimeSyncWindow, DifferentRatesOnOneTimebaseDoNotFalseFail)
{
  std::vector<int64_t> imu;
  for (int64_t value = 0; value <= 2000000000LL; value += 10000000LL) {
    imu.push_back(1000000000LL + value);
  }
  const auto result = teaching_sensor_agent::nearest_neighbor_time_sync({
      {"gnss", {1000000000LL, 2000000000LL, 3000000000LL}}, {"imu", imu}});
  ASSERT_TRUE(result.available);
  EXPECT_NEAR(result.p95_ms, 0.0, 1.0e-12);
  EXPECT_NEAR(result.max_ms, 0.0, 1.0e-12);
}

TEST(TimeSyncWindow, ReportsRealFiftyMillisecondOffset)
{
  const auto result = teaching_sensor_agent::nearest_neighbor_time_sync({
      {"camera", {1000000000LL, 1100000000LL, 1200000000LL}},
      {"lidar", {1050000000LL, 1150000000LL, 1250000000LL}}});
  ASSERT_TRUE(result.available);
  EXPECT_NEAR(result.p95_ms, 50.0, 1.0e-12);
  EXPECT_NEAR(result.max_ms, 50.0, 1.0e-12);
}

TEST(TimeSyncWindow, IgnoresNonOverlappingOldSlowSensorHistory)
{
  constexpr int64_t second = 1000000000LL;
  constexpr int64_t offset = 3000000LL;
  std::vector<int64_t> gnss;
  for (int64_t index = 0; index < 20; ++index) {
    gnss.push_back(index * second);
  }
  std::vector<int64_t> camera;
  for (int64_t index = 0; index <= 30; ++index) {
    camera.push_back(18 * second + index * (second / 30) - offset);
  }
  const auto result = teaching_sensor_agent::nearest_neighbor_time_sync(
    {{"gnss", gnss}, {"camera", camera}});
  ASSERT_TRUE(result.available);
  EXPECT_NEAR(result.p95_ms, 3.0, 0.1);
  EXPECT_LT(result.max_ms, 4.0);
}

TEST(TimeSyncWindow, NoSufficientCommonWindowIsUnavailable)
{
  const auto result = teaching_sensor_agent::nearest_neighbor_time_sync({
      {"gnss", {1000000000LL, 2000000000LL}},
      {"camera", {2500000000LL, 2600000000LL}}});
  EXPECT_FALSE(result.available);
}
