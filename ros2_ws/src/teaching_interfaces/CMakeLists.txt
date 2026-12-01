cmake_minimum_required(VERSION 3.8)
project(teaching_interfaces)

find_package(ament_cmake REQUIRED)
find_package(builtin_interfaces REQUIRED)
find_package(std_msgs REQUIRED)
find_package(rosidl_default_generators REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/SensorStatus.msg"
  "msg/SensorStatusArray.msg"
  "msg/CaptureStatus.msg"
  "msg/PreviewStatus.msg"
  "msg/PreviewStatusArray.msg"
  "srv/CheckConnectivity.srv"
  "srv/CheckTimeSync.srv"
  "srv/StartCapture.srv"
  "srv/CaptureCommand.srv"
  "srv/StopCapture.srv"
  "srv/GetCaptureStatus.srv"
  DEPENDENCIES builtin_interfaces std_msgs
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()
