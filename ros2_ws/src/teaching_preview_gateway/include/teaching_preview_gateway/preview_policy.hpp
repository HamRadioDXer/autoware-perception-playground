#ifndef TEACHING_PREVIEW_GATEWAY__PREVIEW_POLICY_HPP_
#define TEACHING_PREVIEW_GATEWAY__PREVIEW_POLICY_HPP_

#include <cctype>
#include <chrono>
#include <string>

namespace teaching_preview_gateway
{

inline bool is_safe_sensor_id(const std::string & id)
{
  if (id.empty() || id.size() > 64U || !std::isalnum(static_cast<unsigned char>(id.front()))) {
    return false;
  }
  for (const unsigned char character : id) {
    if (!std::isalnum(character) && character != '_' && character != '-') {
      return false;
    }
  }
  return true;
}

inline bool preview_due(
  std::chrono::steady_clock::time_point now,
  std::chrono::steady_clock::time_point previous,
  double maximum_fps)
{
  if (previous.time_since_epoch().count() == 0) {
    return true;
  }
  const auto interval = std::chrono::duration<double>(1.0 / maximum_fps);
  return now - previous >= interval;
}

}  // namespace teaching_preview_gateway

#endif  // TEACHING_PREVIEW_GATEWAY__PREVIEW_POLICY_HPP_
