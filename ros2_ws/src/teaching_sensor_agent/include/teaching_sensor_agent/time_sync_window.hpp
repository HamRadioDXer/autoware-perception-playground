#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <iterator>
#include <limits>
#include <map>
#include <string>
#include <vector>

namespace teaching_sensor_agent
{

struct TimeSyncWindowResult
{
  bool available{false};
  double p95_ms{0.0};
  double max_ms{0.0};
  std::size_t sample_count{0U};
  std::map<std::string, double> offsets_ms;
};

inline double percentile95(std::vector<double> values)
{
  if (values.empty()) {
    return 0.0;
  }
  std::sort(values.begin(), values.end());
  const auto index = static_cast<std::size_t>(
    std::ceil(0.95 * static_cast<double>(values.size())) - 1.0);
  return values[std::min(index, values.size() - 1U)];
}

inline TimeSyncWindowResult nearest_neighbor_time_sync(
  const std::map<std::string, std::vector<int64_t>> & input)
{
  TimeSyncWindowResult result;
  std::map<std::string, std::vector<int64_t>> histories;
  for (const auto & [id, stamps] : input) {
    std::vector<int64_t> valid;
    for (const auto stamp : stamps) {
      if (stamp > 0) {
        valid.push_back(stamp);
      }
    }
    if (!valid.empty()) {
      std::sort(valid.begin(), valid.end());
      histories.emplace(id, std::move(valid));
    }
  }
  if (histories.size() < 2U) {
    return result;
  }

  int64_t overlap_start = 0;
  int64_t overlap_end = std::numeric_limits<int64_t>::max();
  for (const auto & [id, stamps] : histories) {
    (void)id;
    overlap_start = std::max(overlap_start, stamps.front());
    overlap_end = std::min(overlap_end, stamps.back());
  }
  if (overlap_start > overlap_end) {
    return result;
  }

  // The sparsest stream is the reference. Matching its samples into faster
  // streams prevents a 1 Hz GNSS topic from appearing one second out of sync
  // with a 100 Hz IMU merely because their latest callbacks arrived apart.
  const auto reference = std::min_element(
    histories.begin(), histories.end(), [](const auto & left, const auto & right) {
      return left.second.size() < right.second.size();
    });
  std::vector<int64_t> reference_stamps;
  std::copy_if(
    reference->second.begin(), reference->second.end(), std::back_inserter(reference_stamps),
    [overlap_start, overlap_end](const auto stamp) {
      return stamp >= overlap_start && stamp <= overlap_end;
    });
  if (reference_stamps.empty()) {
    return result;
  }
  result.offsets_ms[reference->first] = 0.0;
  std::vector<double> all_offsets;
  for (const auto & [id, stamps] : histories) {
    if (id == reference->first) {
      continue;
    }
    std::vector<double> sensor_offsets;
    for (const auto reference_stamp : reference_stamps) {
      const auto lower = std::lower_bound(stamps.begin(), stamps.end(), reference_stamp);
      int64_t nearest = std::numeric_limits<int64_t>::max();
      if (lower != stamps.end()) {
        nearest = std::min(nearest, std::abs(*lower - reference_stamp));
      }
      if (lower != stamps.begin()) {
        nearest = std::min(nearest, std::abs(*std::prev(lower) - reference_stamp));
      }
      if (nearest != std::numeric_limits<int64_t>::max()) {
        sensor_offsets.push_back(static_cast<double>(nearest) / 1.0e6);
      }
    }
    if (!sensor_offsets.empty()) {
      const double sensor_p95 = percentile95(sensor_offsets);
      result.offsets_ms[id] = sensor_p95;
      all_offsets.insert(all_offsets.end(), sensor_offsets.begin(), sensor_offsets.end());
    }
  }
  if (result.offsets_ms.size() < 2U || all_offsets.empty()) {
    return result;
  }
  result.available = true;
  result.sample_count = all_offsets.size();
  result.p95_ms = percentile95(all_offsets);
  result.max_ms = *std::max_element(all_offsets.begin(), all_offsets.end());
  return result;
}

}  // namespace teaching_sensor_agent
