cmake_minimum_required(VERSION 3.8)
project(python_module)

find_package(ament_cmake REQUIRED)
find_package(catkin_simple REQUIRED)
kalibr_ros2_find_package_components()

catkin_package()

kalibr_ros2_ament_package()
