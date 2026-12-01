cmake_minimum_required(VERSION 3.8)
project(sm_opencv)

set(CMAKE_CXX_STANDARD 14)

find_package(ament_cmake REQUIRED)
find_package(catkin_simple REQUIRED)
kalibr_ros2_find_package_components(
  sm_common
)
find_package(Boost REQUIRED COMPONENTS system)

catkin_package(
  INCLUDE_DIRS include  ${catkin_INCLUDE_DIRS}
  CATKIN_DEPENDS sm_common
  DEPENDS Boost
)
add_definitions(-D__STRICT_ANSI__)

install(DIRECTORY include/
  DESTINATION ${CATKIN_GLOBAL_INCLUDE_DESTINATION}
)

kalibr_ros2_ament_package()
