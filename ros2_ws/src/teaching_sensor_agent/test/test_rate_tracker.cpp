#include <chrono>

#include "gtest/gtest.h"
#include "teaching_sensor_agent/rate_tracker.hpp"

using teaching_sensor_agent::RateTracker;

TEST(RateTracker, ComputesSlidingWindowFrequency)
{
  RateTracker tracker(3U);
  const auto start = RateTracker::Clock::now();
  tracker.observe(start, 10);
  tracker.observe(start + std::chrono::milliseconds(100), 20);
  tracker.observe(start + std::chrono::milliseconds(200), 30);
  EXPECT_NEAR(tracker.hz(), 10.0, 1.0e-9);
  tracker.observe(start + std::chrono::milliseconds(300), 40);
  EXPECT_NEAR(tracker.hz(), 10.0, 1.0e-9);
  EXPECT_EQ(tracker.message_count(), 4U);
  EXPECT_EQ(tracker.last_message_stamp_ns(), 40);
}

TEST(RateTracker, UsesRealArrivalTimeout)
{
  RateTracker tracker(10U);
  const auto start = RateTracker::Clock::now();
  EXPECT_TRUE(tracker.timed_out(start, std::chrono::milliseconds(50)));
  tracker.observe(start);
  EXPECT_FALSE(tracker.timed_out(start + std::chrono::milliseconds(49), std::chrono::milliseconds(50)));
  EXPECT_TRUE(tracker.timed_out(start + std::chrono::milliseconds(51), std::chrono::milliseconds(50)));
}
