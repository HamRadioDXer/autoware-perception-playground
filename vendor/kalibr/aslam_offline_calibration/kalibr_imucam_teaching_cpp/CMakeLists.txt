cmake_minimum_required(VERSION 3.8)
project(kalibr_imucam_teaching_cpp)

set(CMAKE_CXX_STANDARD 14)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

find_package(ament_cmake REQUIRED)
find_package(Qt5 REQUIRED COMPONENTS Widgets Core Gui)
find_package(rclcpp REQUIRED)
find_package(rosbag2_cpp REQUIRED)

set(SOURCES
  src/main.cpp
  src/BagInspector.cpp
  src/MainWindow.cpp
  src/PlotWidget.cpp
  src/ReportData.cpp
)

add_executable(kalibr_imucam_ui_cpp ${SOURCES}
  include/kalibr_imucam_teaching_cpp/BagInspector.hpp
  include/kalibr_imucam_teaching_cpp/MainWindow.hpp
  include/kalibr_imucam_teaching_cpp/PlotWidget.hpp
  include/kalibr_imucam_teaching_cpp/ReportData.hpp
)

target_include_directories(kalibr_imucam_ui_cpp PRIVATE include)

target_link_libraries(kalibr_imucam_ui_cpp
  Qt5::Widgets
  Qt5::Core
  Qt5::Gui
  rclcpp::rclcpp
  rosbag2_cpp::rosbag2_cpp
)

install(TARGETS kalibr_imucam_ui_cpp
  RUNTIME DESTINATION lib/${PROJECT_NAME}
)

ament_package()
