cmake_minimum_required(VERSION 3.18)
if(NOT DEFINED CMAKE_CUDA_COMPILER)
  set(CMAKE_CUDA_COMPILER /usr/local/cuda/bin/nvcc CACHE FILEPATH "CUDA compiler")
endif()
if(NOT DEFINED CMAKE_CUDA_ARCHITECTURES)
  set(CMAKE_CUDA_ARCHITECTURES 87 CACHE STRING "Orin CUDA architecture")
endif()
project(meteor_live LANGUAGES CXX CUDA)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CUDA_STANDARD 17)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

# camera_hub consumer ABI headers (v4l2_gmsl2_driver/native/include)
set(CAMERA_HUB_INCLUDE /home/jetson/v4l2_gmsl2_driver/native/include CACHE PATH "camera_hub include dir")
find_package(CUDAToolkit REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs)

# camera_hub plugin: resample + RGB planar into the shm ring
add_library(meteor_tap SHARED tap/meteor_tap.cu)
target_include_directories(meteor_tap PRIVATE include ${CAMERA_HUB_INCLUDE})
target_link_libraries(meteor_tap PRIVATE CUDA::cudart rt)
set_target_properties(meteor_tap PROPERTIES CUDA_RUNTIME_LIBRARY Shared POSITION_INDEPENDENT_CODE ON)

add_executable(tap_read tools/tap_read.cpp)
target_include_directories(tap_read PRIVATE include)
target_link_libraries(tap_read PRIVATE CUDA::cudart ${OpenCV_LIBS} rt)

add_executable(tap_selftest tools/tap_selftest.cpp)
target_include_directories(tap_selftest PRIVATE include ${CAMERA_HUB_INCLUDE})
target_link_libraries(tap_selftest PRIVATE CUDA::cudart ${OpenCV_LIBS} rt ${CMAKE_DL_LIBS})

# ---- meteor_live: multi-camera inference on the tap rings -------------------------
set(METEOR_CPP_DIR ${CMAKE_CURRENT_SOURCE_DIR}/../deploy/cpp CACHE PATH "METEOR deploy/cpp sources")
find_path(TENSORRT_INCLUDE_DIR NvInfer.h PATHS /usr/include/aarch64-linux-gnu /usr/include)
find_library(TENSORRT_NVINFER_LIB nvinfer PATHS /usr/lib/aarch64-linux-gnu)
find_library(TENSORRT_NVINFER_PLUGIN_LIB nvinfer_plugin PATHS /usr/lib/aarch64-linux-gnu)
find_package(ZLIB REQUIRED)
find_package(Threads REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs videoio)

add_executable(meteor_live src/meteor_live.cpp
  ${METEOR_CPP_DIR}/meteor_rt.cpp ${METEOR_CPP_DIR}/render.cpp ${METEOR_CPP_DIR}/viz.cpp ${METEOR_CPP_DIR}/decode.cpp)
target_include_directories(meteor_live PRIVATE include src ${METEOR_CPP_DIR} ${TENSORRT_INCLUDE_DIR})
target_link_libraries(meteor_live PRIVATE ${TENSORRT_NVINFER_LIB} ${TENSORRT_NVINFER_PLUGIN_LIB} CUDA::cudart
  ${OpenCV_LIBS} ZLIB::ZLIB Threads::Threads ${CMAKE_DL_LIBS} rt)

add_executable(meteor_replay_feed tools/meteor_replay_feed.cpp)
target_include_directories(meteor_replay_feed PRIVATE include ${METEOR_CPP_DIR})
target_link_libraries(meteor_replay_feed PRIVATE CUDA::cudart ${OpenCV_LIBS} ZLIB::ZLIB rt)

enable_testing()
add_executable(frame_select_test tests/frame_select_test.cpp)
target_include_directories(frame_select_test PRIVATE src)
add_test(NAME frame_select COMMAND frame_select_test)
