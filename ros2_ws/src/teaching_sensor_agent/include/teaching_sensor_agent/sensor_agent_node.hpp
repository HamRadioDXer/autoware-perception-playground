#ifndef TEACHING_SENSOR_AGENT__SENSOR_AGENT_NODE_HPP_
#define TEACHING_SENSOR_AGENT__SENSOR_AGENT_NODE_HPP_

#include <memory>

#include "rclcpp/rclcpp.hpp"

namespace teaching_sensor_agent
{

class SensorAgentNode : public rclcpp::Node
{
public:
  explicit SensorAgentNode(const rclcpp::NodeOptions & options = rclcpp::NodeOptions());
  ~SensorAgentNode() override;

private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

}  // namespace teaching_sensor_agent

#endif  // TEACHING_SENSOR_AGENT__SENSOR_AGENT_NODE_HPP_
