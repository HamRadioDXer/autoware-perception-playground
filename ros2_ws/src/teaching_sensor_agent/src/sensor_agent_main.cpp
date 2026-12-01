#include "teaching_sensor_agent/sensor_agent_node.hpp"

#include <memory>

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<teaching_sensor_agent::SensorAgentNode>());
  rclcpp::shutdown();
  return 0;
}
