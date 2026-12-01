#ifndef TEACHING_PREVIEW_GATEWAY__PREVIEW_GATEWAY_NODE_HPP_
#define TEACHING_PREVIEW_GATEWAY__PREVIEW_GATEWAY_NODE_HPP_

#include <memory>

#include "rclcpp/rclcpp.hpp"

namespace teaching_preview_gateway
{

class PreviewGatewayNode : public rclcpp::Node
{
public:
  explicit PreviewGatewayNode(const rclcpp::NodeOptions & options = rclcpp::NodeOptions());
  ~PreviewGatewayNode() override;

private:
  class Impl;
  std::unique_ptr<Impl> impl_;
};

}  // namespace teaching_preview_gateway

#endif  // TEACHING_PREVIEW_GATEWAY__PREVIEW_GATEWAY_NODE_HPP_
