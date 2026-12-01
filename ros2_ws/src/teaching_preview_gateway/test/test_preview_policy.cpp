#include <chrono>

#include "gtest/gtest.h"
#include "teaching_preview_gateway/preview_policy.hpp"

using teaching_preview_gateway::is_safe_sensor_id;
using teaching_preview_gateway::preview_due;

TEST(PreviewPolicy, RejectsPathLikeSensorIds)
{
  EXPECT_TRUE(is_safe_sensor_id("cam_front-left"));
  EXPECT_FALSE(is_safe_sensor_id("../camera"));
  EXPECT_FALSE(is_safe_sensor_id("camera/one"));
  EXPECT_FALSE(is_safe_sensor_id(""));
}

TEST(PreviewPolicy, EnforcesRateLimit)
{
  const auto start = std::chrono::steady_clock::now();
  EXPECT_TRUE(preview_due(start, {}, 5.0));
  EXPECT_FALSE(preview_due(start + std::chrono::milliseconds(199), start, 5.0));
  EXPECT_TRUE(preview_due(start + std::chrono::milliseconds(200), start, 5.0));
}
