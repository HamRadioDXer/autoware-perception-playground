cmake_minimum_required(VERSION 3.8)
project(teaching_sensor_agent)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(can_msgs REQUIRED)
find_package(diagnostic_msgs REQUIRED)
find_package(teaching_interfaces REQUIRED)

add_library(sensor_agent_core SHARED src/sensor_agent_node.cpp)
target_include_directories(sensor_agent_core PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
ament_target_dependencies(sensor_agent_core
  rclcpp sensor_msgs can_msgs diagnostic_msgs teaching_interfaces)

add_executable(teaching_sensor_agent_node src/sensor_agent_main.cpp)
target_link_libraries(teaching_sensor_agent_node sensor_agent_core)
ament_target_dependencies(teaching_sensor_agent_node rclcpp)

add_executable(teaching_io_bridge_node src/io_bridge_node.cpp)
target_include_directories(teaching_io_bridge_node PRIVATE include)
ament_target_dependencies(teaching_io_bridge_node rclcpp can_msgs diagnostic_msgs)

add_executable(teaching_sensor_mock_publisher src/mock_sensor_publisher.cpp)
ament_target_dependencies(teaching_sensor_mock_publisher rclcpp sensor_msgs)

install(TARGETS sensor_agent_core teaching_sensor_agent_node teaching_sensor_mock_publisher teaching_io_bridge_node
  EXPORT export_${PROJECT_NAME}
  ARCHIVE DESTINATION lib
  LIBRARY DESTINATION lib
  RUNTIME DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY include/ DESTINATION include)
install(DIRECTORY config launch DESTINATION share/${PROJECT_NAME})
install(FILES README.md DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(test_rate_tracker test/test_rate_tracker.cpp)
  target_include_directories(test_rate_tracker PRIVATE include)
  ament_add_gtest(test_atomic_snapshot test/test_atomic_snapshot.cpp)
  target_include_directories(test_atomic_snapshot PRIVATE include)
  ament_add_gtest(test_auxiliary_checks test/test_auxiliary_checks.cpp)
  target_include_directories(test_auxiliary_checks PRIVATE include)
  ament_add_gtest(test_time_sync_window test/test_time_sync_window.cpp)
  target_include_directories(test_time_sync_window PRIVATE include)
  ament_add_gtest(test_sensor_validity test/test_sensor_validity.cpp)
  target_include_directories(test_sensor_validity PRIVATE include)
  ament_target_dependencies(test_sensor_validity sensor_msgs)

  ament_add_gtest(test_interface_diagnostics test/test_interface_diagnostics.cpp)
  target_include_directories(test_interface_diagnostics PRIVATE include)
  ament_target_dependencies(test_interface_diagnostics diagnostic_msgs)

  find_package(launch_testing_ament_cmake REQUIRED)
  add_launch_test(
    test/test_ros_input_contract_launch.py
    TIMEOUT 60
    ENV
      "ROS_DOMAIN_ID=121"
      "RMW_IMPLEMENTATION=rmw_fastrtps_cpp"
      "FASTRTPS_DEFAULT_PROFILES_FILE=${CMAKE_CURRENT_SOURCE_DIR}/test/fastdds_shm_profile.xml")
  add_launch_test(
    test/test_sensor_agent_launch.py
    TIMEOUT 30
    ENV
      "RMW_IMPLEMENTATION=rmw_fastrtps_cpp"
      "FASTRTPS_DEFAULT_PROFILES_FILE=${CMAKE_CURRENT_SOURCE_DIR}/test/fastdds_shm_profile.xml")
endif()

ament_export_targets(export_${PROJECT_NAME} HAS_LIBRARY_TARGET)
ament_export_dependencies(rclcpp sensor_msgs can_msgs diagnostic_msgs teaching_interfaces)
ament_package()
