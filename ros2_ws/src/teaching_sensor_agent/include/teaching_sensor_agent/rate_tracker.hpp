#ifndef TEACHING_SENSOR_AGENT__RATE_TRACKER_HPP_
#define TEACHING_SENSOR_AGENT__RATE_TRACKER_HPP_

#include <algorithm>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <vector>

namespace teaching_sensor_agent
{

class RateTracker
{
public:
  using Clock = std::chrono::steady_clock;
  explicit RateTracker(std::size_t window_size = 30)
  : window_size_(std::max<std::size_t>(window_size, 2U)) {}

  void observe(Clock::time_point arrival, int64_t message_stamp_ns = 0)
  {
    arrivals_.push_back(arrival);
    while (arrivals_.size() > window_size_) {
      arrivals_.pop_front();
    }
    last_arrival_ = arrival;
    last_message_stamp_ns_ = message_stamp_ns;
    if (message_stamp_ns > 0) {
      message_stamps_ns_.push_back(message_stamp_ns);
      while (message_stamps_ns_.size() > window_size_) {
        message_stamps_ns_.pop_front();
      }
    }
    ++message_count_;
  }

  double hz() const
  {
    if (arrivals_.size() < 2U) {
      return 0.0;
    }
    const auto seconds = std::chrono::duration<double>(arrivals_.back() - arrivals_.front()).count();
    return seconds > 0.0 ? static_cast<double>(arrivals_.size() - 1U) / seconds : 0.0;
  }

  bool seen() const {return message_count_ > 0U;}

  bool timed_out(Clock::time_point now, std::chrono::milliseconds timeout) const
  {
    return !seen() || now - last_arrival_ > timeout;
  }

  double age_ms(Clock::time_point now) const
  {
    if (!seen()) {
      return -1.0;
    }
    return std::chrono::duration<double, std::milli>(now - last_arrival_).count();
  }

  uint64_t message_count() const {return message_count_;}
  int64_t last_message_stamp_ns() const {return last_message_stamp_ns_;}
  std::vector<int64_t> message_stamps_ns() const
  {
    return {message_stamps_ns_.begin(), message_stamps_ns_.end()};
  }

private:
  std::size_t window_size_;
  std::deque<Clock::time_point> arrivals_;
  Clock::time_point last_arrival_{};
  uint64_t message_count_{0U};
  int64_t last_message_stamp_ns_{0};
  std::deque<int64_t> message_stamps_ns_;
};

}  // namespace teaching_sensor_agent

#endif  // TEACHING_SENSOR_AGENT__RATE_TRACKER_HPP_
