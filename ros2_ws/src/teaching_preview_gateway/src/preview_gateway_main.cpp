#include "teaching_preview_gateway/preview_gateway_node.hpp"

#include <memory>

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<teaching_preview_gateway::PreviewGatewayNode>());
  rclcpp::shutdown();
  return 0;
}
