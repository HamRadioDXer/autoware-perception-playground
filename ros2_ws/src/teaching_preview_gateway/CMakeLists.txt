cmake_minimum_required(VERSION 3.8)
project(teaching_preview_gateway)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(cv_bridge REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs)
find_package(teaching_interfaces REQUIRED)

add_library(preview_gateway_core SHARED src/preview_gateway_node.cpp)
target_include_directories(preview_gateway_core PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>
  ${OpenCV_INCLUDE_DIRS})
ament_target_dependencies(preview_gateway_core rclcpp sensor_msgs cv_bridge teaching_interfaces)
target_link_libraries(preview_gateway_core ${OpenCV_LIBRARIES})

add_executable(teaching_preview_gateway_node src/preview_gateway_main.cpp)
target_link_libraries(teaching_preview_gateway_node preview_gateway_core)
ament_target_dependencies(teaching_preview_gateway_node rclcpp)

install(TARGETS preview_gateway_core teaching_preview_gateway_node
  EXPORT export_${PROJECT_NAME}
  ARCHIVE DESTINATION lib
  LIBRARY DESTINATION lib
  RUNTIME DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY include/ DESTINATION include)
install(DIRECTORY config launch DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(test_preview_policy test/test_preview_policy.cpp)
  target_include_directories(test_preview_policy PRIVATE include)
endif()

ament_export_targets(export_${PROJECT_NAME} HAS_LIBRARY_TARGET)
ament_export_dependencies(rclcpp sensor_msgs cv_bridge teaching_interfaces)
ament_package()
