cmake_minimum_required(VERSION 3.18)
project(ufldv2_ros2 LANGUAGES C CXX CUDA)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(CUDAToolkit REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs videoio highgui)

find_path(TENSORRT_INCLUDE_DIR NvInfer.h
  PATHS
    /usr/include/${CMAKE_LIBRARY_ARCHITECTURE}
    /usr/include/x86_64-linux-gnu
    /usr/include/aarch64-linux-gnu
    /usr/local/TensorRT/include
  REQUIRED)
find_library(TENSORRT_LIBRARY nvinfer
  PATHS
    /usr/lib/${CMAKE_LIBRARY_ARCHITECTURE}
    /usr/lib/x86_64-linux-gnu
    /usr/lib/aarch64-linux-gnu
    /usr/local/TensorRT/lib
  REQUIRED)
find_library(TENSORRT_ONNX_LIBRARY nvonnxparser
  PATHS
    /usr/lib/${CMAKE_LIBRARY_ARCHITECTURE}
    /usr/lib/x86_64-linux-gnu
    /usr/lib/aarch64-linux-gnu
    /usr/local/TensorRT/lib
  REQUIRED)

add_library(ufldv2_runtime
  src/detector.cpp
  src/preprocess.cu
)
target_include_directories(ufldv2_runtime
  PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
    ${TENSORRT_INCLUDE_DIR}
    ${CUDAToolkit_INCLUDE_DIRS}
)
target_link_libraries(ufldv2_runtime
  PUBLIC ${OpenCV_LIBS} ${TENSORRT_LIBRARY} CUDA::cudart
)
target_compile_options(ufldv2_runtime PRIVATE
  $<$<COMPILE_LANGUAGE:CXX>:-Wall;-Wextra;-Wpedantic>)
set_target_properties(ufldv2_runtime PROPERTIES
  CUDA_STANDARD 17
  CUDA_STANDARD_REQUIRED ON
)

add_executable(ufldv2_demo src/main.cpp)
target_link_libraries(ufldv2_demo PRIVATE ufldv2_runtime)

add_executable(ufldv2_build_engine
  src/engine_builder.cpp
  src/int8_calibrator.cpp
)
target_include_directories(ufldv2_build_engine PRIVATE ${TENSORRT_INCLUDE_DIR})
target_link_libraries(ufldv2_build_engine PRIVATE
  ufldv2_runtime
  ${TENSORRT_ONNX_LIBRARY}
)
target_compile_options(ufldv2_build_engine PRIVATE
  -Wall -Wextra -Wpedantic -Wno-deprecated-declarations)

include(CTest)
if(BUILD_TESTING)
  add_executable(postprocess_test tests/postprocess_test.cpp)
  target_link_libraries(postprocess_test PRIVATE ufldv2_runtime)
  add_test(NAME postprocess_test COMMAND postprocess_test)
endif()

# The same inference library can be built without ROS 2. When an ament
# environment is sourced, also build and install the low-latency ROS 2 node.
find_package(ament_cmake QUIET)
if(ament_cmake_FOUND)
  find_package(cv_bridge REQUIRED)
  find_package(rclcpp REQUIRED)
  find_package(rosidl_default_generators REQUIRED)
  find_package(sensor_msgs REQUIRED)
  find_package(std_msgs REQUIRED)

  rosidl_generate_interfaces(${PROJECT_NAME}
    "msg/LanePoint.msg"
    "msg/Lane.msg"
    "msg/LaneArray.msg"
    DEPENDENCIES std_msgs
  )

  add_executable(ufldv2_ros2_node src/ros2_node.cpp)
  target_link_libraries(ufldv2_ros2_node ufldv2_runtime)
  ament_target_dependencies(ufldv2_ros2_node
    cv_bridge
    rclcpp
    sensor_msgs
    std_msgs
  )
  rosidl_get_typesupport_target(cpp_typesupport_target
    ${PROJECT_NAME} rosidl_typesupport_cpp)
  target_link_libraries(ufldv2_ros2_node "${cpp_typesupport_target}")

  install(TARGETS
    ufldv2_runtime
    ufldv2_demo
    ufldv2_build_engine
    ufldv2_ros2_node
    ARCHIVE DESTINATION lib
    LIBRARY DESTINATION lib
    RUNTIME DESTINATION lib/${PROJECT_NAME}
  )
  install(DIRECTORY include/ DESTINATION include)
  install(DIRECTORY launch config DESTINATION share/${PROJECT_NAME})
  install(PROGRAMS scripts/ros2_image_publisher.py
    DESTINATION lib/${PROJECT_NAME})
  install(DIRECTORY models/ DESTINATION share/${PROJECT_NAME}/models
    FILES_MATCHING PATTERN "*.engine")

  ament_export_include_directories(include)
  ament_export_dependencies(rosidl_default_runtime)
  ament_package()
endif()
