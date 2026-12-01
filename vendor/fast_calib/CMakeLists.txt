cmake_minimum_required(VERSION 3.8)
project(fast_calib)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(
    -Wall -Wextra -Wpedantic
    -ffile-prefix-map=${CMAKE_SOURCE_DIR}=.
    -fmacro-prefix-map=${CMAKE_SOURCE_DIR}=.
  )
endif()

set(CMAKE_BUILD_TYPE Release)
if(CMAKE_BUILD_TYPE STREQUAL "Release")
  add_compile_options(-O3)
endif()

# ---- ROS2 dependencies ----
find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(pcl_ros REQUIRED)
find_package(pcl_conversions REQUIRED)
find_package(rosbag2_cpp REQUIRED)
find_package(rosbag2_storage REQUIRED)
find_package(livox_ros_driver2 REQUIRED)
find_package(ament_index_cpp REQUIRED)

# ---- Third-party dependencies ----
find_package(PCL 1.10 REQUIRED)
find_package(OpenCV REQUIRED)

set(COMMON_DEPS
  rclcpp
  sensor_msgs
  geometry_msgs
  pcl_ros
  pcl_conversions
  rosbag2_cpp
  rosbag2_storage
  livox_ros_driver2
  ament_index_cpp
)

include_directories(
  include
  ${PCL_INCLUDE_DIRS}
  ${OpenCV_INCLUDE_DIRS}
)

# ---- fast_calib (single-scene calibration) ----
add_executable(fast_calib src/main.cpp)
ament_target_dependencies(fast_calib ${COMMON_DEPS})
target_link_libraries(fast_calib
  ${PCL_LIBRARIES}
  ${OpenCV_LIBRARIES}
)

# ---- lidar_center_test ----
add_executable(lidar_center_test src/lidar_center_test.cpp)
ament_target_dependencies(lidar_center_test ${COMMON_DEPS})
target_link_libraries(lidar_center_test
  ${PCL_LIBRARIES}
  ${OpenCV_LIBRARIES}
)

# ---- multi_fast_calib ----
add_executable(multi_fast_calib src/multi_scene.cpp)
ament_target_dependencies(multi_fast_calib ${COMMON_DEPS})
target_link_libraries(multi_fast_calib
  ${PCL_LIBRARIES}
  ${OpenCV_LIBRARIES}
)

# ---- Install ----
add_executable(fast_calib_teaching src/teaching_detect.cpp)
ament_target_dependencies(fast_calib_teaching ${COMMON_DEPS})
target_link_libraries(fast_calib_teaching ${PCL_LIBRARIES} ${OpenCV_LIBRARIES})

install(TARGETS fast_calib lidar_center_test multi_fast_calib fast_calib_teaching
  DESTINATION lib/${PROJECT_NAME}
)
install(PROGRAMS scripts/fast_calib_gui.py scripts/distance_filter_tool.py
  DESTINATION lib/${PROJECT_NAME}
)
install(FILES scripts/ui_theme.py scripts/teaching_mode.py DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY scripts/ui_assets DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY launch config rviz_cfg
  DESTINATION share/${PROJECT_NAME}
)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  ament_lint_auto_find_test_dependencies()
endif()

ament_package()
