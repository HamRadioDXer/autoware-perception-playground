// ROS2 redirect: forward to livox_ros_driver2 generated header
// and expose the type in the original livox_ros_driver namespace for
// backward compatibility with code that uses livox_ros_driver::CustomPoint.

#pragma once

#include "livox_ros_driver2/msg/custom_point.hpp"

namespace livox_ros_driver
{
using CustomPoint      = livox_ros_driver2::msg::CustomPoint;
using CustomPointPtr   = livox_ros_driver2::msg::CustomPoint::SharedPtr;
using CustomPointConstPtr = livox_ros_driver2::msg::CustomPoint::ConstSharedPtr;
}  // namespace livox_ros_driver
