cmake_minimum_required(VERSION 3.8)
project(catkin_simple)

find_package(ament_cmake REQUIRED)

install(DIRECTORY cmake/
  DESTINATION share/${PROJECT_NAME}/cmake
)

ament_package(CONFIG_EXTRAS cmake/catkin_simple-extras.cmake)
