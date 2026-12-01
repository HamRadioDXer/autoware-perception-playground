#include "teaching_bag_manager/bag_manager_node.hpp"

#include <memory>

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<teaching_bag_manager::BagManagerNode>());
  rclcpp::shutdown();
  return 0;
}
