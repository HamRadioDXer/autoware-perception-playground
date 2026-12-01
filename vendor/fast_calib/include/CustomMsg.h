// ROS2 redirect: forward to livox_ros_driver2 generated header
// and expose the type in the original livox_ros_driver namespace for
// backward compatibility with code that uses livox_ros_driver::CustomMsg.

#pragma once

#include "livox_ros_driver2/msg/custom_msg.hpp"

namespace livox_ros_driver
{
using CustomMsg      = livox_ros_driver2::msg::CustomMsg;
using CustomMsgPtr   = livox_ros_driver2::msg::CustomMsg::SharedPtr;
using CustomMsgConstPtr = livox_ros_driver2::msg::CustomMsg::ConstSharedPtr;
}  // namespace livox_ros_driver
