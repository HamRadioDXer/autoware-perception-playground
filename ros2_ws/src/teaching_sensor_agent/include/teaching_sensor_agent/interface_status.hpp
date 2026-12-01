#pragma once
#include <string>

namespace teaching_sensor_agent
{
struct AuxiliaryCheck
{
  std::string id;
  std::string expected;
  bool required{true};
  bool pass{false};
  std::string detail;
  std::string quality{"UNKNOWN"};
  std::string topic;
  std::string diagnostic_name;
  double age_ms{-1.0};
};
}  // namespace teaching_sensor_agent
