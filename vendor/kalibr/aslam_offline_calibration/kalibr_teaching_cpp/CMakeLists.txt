cmake_minimum_required(VERSION 3.8)
project(kalibr_teaching_cpp)

set(CMAKE_CXX_STANDARD 14)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)

find_package(ament_cmake REQUIRED)
find_package(catkin_simple REQUIRED)
find_package(Qt5 REQUIRED COMPONENTS Widgets Core Gui Network)
find_package(OpenCV REQUIRED)
find_package(cv_bridge REQUIRED)
find_package(rosbag2_cpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(rclcpp REQUIRED)
find_package(SQLite3 REQUIRED)

kalibr_ros2_find_package_components(
  aslam_cameras_april
  aslam_cameras
  sm_common
  sm_eigen
)

set(SOURCES
  src/MainWindow.cpp
  src/TeachingApi.cpp
  src/TeachingWindow.cpp
  src/ReviewWorker.cpp
  src/RosbagIndex.cpp
  src/TargetDetector.cpp
  src/FrameInspector.cpp
  src/PoseGuidance.cpp
  src/SelectedFramesModel.cpp
  src/FilteredBagExporter.cpp
  src/FastCalibYamlExporter.cpp
  src/KalibrJobRunner.cpp
  src/AppSettings.cpp
  src/ThemeManager.cpp
  src/CalibReportLoader.cpp
  src/widgets/PoseGuidancePanel.cpp
  src/widgets/SettingsDialog.cpp
  src/widgets/PlotCanvas.cpp
  src/widgets/CalibPlotWidgets.cpp
  src/widgets/PoseTrajectory3DView.cpp
  src/widgets/ReprojectionCorners3DView.cpp
  src/widgets/CalibReportPanel.cpp
)

add_library(kalibr_teaching_workbench STATIC ${SOURCES}
  resources/workbench.qrc
  include/kalibr_teaching_cpp/ReviewWorker.hpp
  include/kalibr_teaching_cpp/MainWindow.hpp
  include/kalibr_teaching_cpp/TeachingApi.hpp
  include/kalibr_teaching_cpp/TeachingWindow.hpp
  include/kalibr_teaching_cpp/FastCalibYamlExporter.hpp
  include/kalibr_teaching_cpp/widgets/PoseGuidancePanel.hpp
  include/kalibr_teaching_cpp/widgets/SettingsDialog.hpp
  include/kalibr_teaching_cpp/widgets/PlotCanvas.hpp
  include/kalibr_teaching_cpp/widgets/PoseTrajectory3DView.hpp
  include/kalibr_teaching_cpp/widgets/ReprojectionCorners3DView.hpp
  include/kalibr_teaching_cpp/widgets/CalibReportPanel.hpp
)

target_include_directories(kalibr_teaching_workbench PUBLIC
  include
  ${catkin_INCLUDE_DIRS}
)

target_link_libraries(kalibr_teaching_workbench PUBLIC
  Qt5::Widgets
  Qt5::Core
  Qt5::Gui
  Qt5::Network
  ${catkin_LIBRARIES}
  ${OpenCV_LIBS}
  cv_bridge::cv_bridge
  rosbag2_cpp::rosbag2_cpp
  SQLite::SQLite3
)

add_executable(kalibr_teaching_ui_cpp src/main.cpp)
target_link_libraries(kalibr_teaching_ui_cpp PRIVATE kalibr_teaching_workbench)

install(TARGETS kalibr_teaching_ui_cpp
  RUNTIME DESTINATION lib/${PROJECT_NAME}
)

install(DIRECTORY resources/
  DESTINATION share/${PROJECT_NAME}/resources
)
install(FILES WORKBENCH_V2.md DESTINATION share/${PROJECT_NAME})
install(DIRECTORY docs/ DESTINATION share/${PROJECT_NAME}/docs)

if(BUILD_TESTING)
  enable_testing()
  find_package(Qt5 REQUIRED COMPONENTS Test)
  add_executable(kalibr_teaching_mode_test test/TeachingModeTest.cpp)
  target_link_libraries(kalibr_teaching_mode_test PRIVATE kalibr_teaching_workbench Qt5::Test Qt5::Network)
  add_test(NAME kalibr_teaching_mode COMMAND kalibr_teaching_mode_test)
  set_tests_properties(kalibr_teaching_mode PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen" TIMEOUT 120)
  add_executable(kalibr_workbench_test test/WorkbenchTest.cpp)
  target_link_libraries(kalibr_workbench_test PRIVATE kalibr_teaching_workbench Qt5::Test)
  add_test(NAME kalibr_workbench_interactions COMMAND kalibr_workbench_test)
  set_tests_properties(kalibr_workbench_interactions PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen;MPLBACKEND=Agg" TIMEOUT 120)
  add_executable(filtered_bag_exporter_test
    test/FilteredBagExporterIntegrationTest.cpp
    src/FilteredBagExporter.cpp
    src/RosbagIndex.cpp
    src/SelectedFramesModel.cpp
  )
  target_include_directories(filtered_bag_exporter_test PRIVATE include)
  target_link_libraries(filtered_bag_exporter_test
    Qt5::Core
    ${OpenCV_LIBS}
    cv_bridge::cv_bridge
    rosbag2_cpp::rosbag2_cpp
    SQLite::SQLite3
  )
  add_test(NAME filtered_bag_exporter_integration COMMAND filtered_bag_exporter_test)

  add_executable(fast_calib_yaml_exporter_test
    test/FastCalibYamlExporterTest.cpp
    src/FastCalibYamlExporter.cpp
  )
  target_include_directories(fast_calib_yaml_exporter_test PRIVATE include)
  target_link_libraries(fast_calib_yaml_exporter_test Qt5::Core)
  add_test(NAME fast_calib_yaml_exporter COMMAND fast_calib_yaml_exporter_test)
endif()

ament_package()
