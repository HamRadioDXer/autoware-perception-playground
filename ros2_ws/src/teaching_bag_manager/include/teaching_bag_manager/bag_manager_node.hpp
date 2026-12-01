#ifndef TEACHING_BAG_MANAGER__BAG_MANAGER_NODE_HPP_
#define TEACHING_BAG_MANAGER__BAG_MANAGER_NODE_HPP_

#include <memory>

#include "rclcpp/rclcpp.hpp"

namespace teaching_bag_manager
{

class BagManagerNode : public rclcpp::Node
{
public:
  explicit BagManagerNode(const rclcpp::NodeOptions & options = rclcpp::NodeOptions());
  ~BagManagerNode() override;

private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

}  // namespace teaching_bag_manager

#endif  // TEACHING_BAG_MANAGER__BAG_MANAGER_NODE_HPP_
