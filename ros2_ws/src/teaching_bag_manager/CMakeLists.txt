cmake_minimum_required(VERSION 3.8)
project(teaching_bag_manager)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(rosbag2_cpp REQUIRED)
find_package(rosbag2_storage REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(std_msgs REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgcodecs)
find_package(can_msgs REQUIRED)
find_package(tf2_msgs REQUIRED)
find_package(teaching_interfaces REQUIRED)
find_package(nlohmann_json REQUIRED)

add_library(bag_manager_core SHARED src/bag_manager_node.cpp)
target_include_directories(bag_manager_core PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
ament_target_dependencies(bag_manager_core
  rclcpp rosbag2_cpp rosbag2_storage sensor_msgs can_msgs tf2_msgs teaching_interfaces)
target_link_libraries(bag_manager_core nlohmann_json::nlohmann_json)

add_executable(teaching_bag_manager_node src/bag_manager_main.cpp)
target_link_libraries(teaching_bag_manager_node bag_manager_core)
ament_target_dependencies(teaching_bag_manager_node rclcpp)

add_executable(teaching_selected_capture_node src/selected_capture_node.cpp)
target_include_directories(teaching_selected_capture_node PRIVATE include ${OpenCV_INCLUDE_DIRS})
ament_target_dependencies(teaching_selected_capture_node rclcpp rosbag2_cpp rosbag2_storage sensor_msgs std_msgs can_msgs tf2_msgs teaching_interfaces)
target_link_libraries(teaching_selected_capture_node nlohmann_json::nlohmann_json ${OpenCV_LIBRARIES})
install(PROGRAMS selected_capture_dispatcher.py DESTINATION lib/${PROJECT_NAME})

install(TARGETS bag_manager_core teaching_bag_manager_node teaching_selected_capture_node
  EXPORT export_${PROJECT_NAME}
  ARCHIVE DESTINATION lib
  LIBRARY DESTINATION lib
  RUNTIME DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY include/ DESTINATION include)
install(DIRECTORY config launch DESTINATION share/${PROJECT_NAME})
install(FILES README.md DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(test_dataset_policy test/test_dataset_policy.cpp)
  target_include_directories(test_dataset_policy PRIVATE include)
  ament_add_gtest(test_job_contract test/test_job_contract.cpp)
  target_include_directories(test_job_contract PRIVATE include)
  target_link_libraries(test_job_contract nlohmann_json::nlohmann_json)

  find_package(launch_testing_ament_cmake REQUIRED)
  add_launch_test(
    test/test_bag_file_contract_launch.py
    TIMEOUT 30
    ENV
      "RMW_IMPLEMENTATION=rmw_fastrtps_cpp"
      "FASTRTPS_DEFAULT_PROFILES_FILE=${CMAKE_CURRENT_SOURCE_DIR}/test/fastdds_shm_profile.xml")
endif()

ament_export_targets(export_${PROJECT_NAME} HAS_LIBRARY_TARGET)
ament_export_dependencies(
  rclcpp rosbag2_cpp rosbag2_storage sensor_msgs can_msgs tf2_msgs teaching_interfaces)
ament_package()
