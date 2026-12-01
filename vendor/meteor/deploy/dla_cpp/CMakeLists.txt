cmake_minimum_required(VERSION 3.18)
project(meteor_dla_cpp VERSION 3.0.0 LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
find_package(CUDAToolkit REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs videoio freetype)
find_package(OpenSSL REQUIRED)
find_package(ZLIB REQUIRED)
find_package(Threads REQUIRED)
find_path(TRT_INCLUDE NvInfer.h PATHS /usr/include/aarch64-linux-gnu /usr/include)
find_library(TRT_LIB nvinfer REQUIRED)
find_library(TRT_PLUGIN nvinfer_plugin REQUIRED)
add_executable(meteor_dla main.cpp ../cpp/render.cpp ../cpp/viz.cpp ../cpp/decode.cpp)
target_include_directories(meteor_dla PRIVATE ${TRT_INCLUDE} ${OpenCV_INCLUDE_DIRS} ../cpp)
target_link_libraries(meteor_dla PRIVATE ${TRT_LIB} ${TRT_PLUGIN} CUDA::cudart
  ${OpenCV_LIBS} OpenSSL::Crypto ZLIB::ZLIB Threads::Threads ${CMAKE_DL_LIBS})
target_compile_options(meteor_dla PRIVATE -Wall -Wextra -Wpedantic)
install(TARGETS meteor_dla RUNTIME DESTINATION bin)

# Per-frame teaching adapter; the validated batch executable above is retained.
add_executable(meteor_teaching teaching_main.cpp ../cpp/render.cpp ../cpp/viz.cpp ../cpp/decode.cpp)
target_include_directories(meteor_teaching PRIVATE ${TRT_INCLUDE} ${OpenCV_INCLUDE_DIRS} ../cpp)
target_link_libraries(meteor_teaching PRIVATE ${TRT_LIB} ${TRT_PLUGIN} CUDA::cudart
  ${OpenCV_LIBS} OpenSSL::Crypto ZLIB::ZLIB Threads::Threads ${CMAKE_DL_LIBS})
target_compile_options(meteor_teaching PRIVATE -Wall -Wextra -Wpedantic)
install(TARGETS meteor_teaching RUNTIME DESTINATION bin)

# Live adapter reuses the validated dual-DLA runtime.
set(METEOR_LIVE_DIR ${CMAKE_CURRENT_SOURCE_DIR}/../../live)
add_executable(meteor_dla_live live_main.cpp ../cpp/decode.cpp)
add_executable(meteor_dla_replay live_replay.cpp)
add_executable(meteor_dla_read live_read.cpp)
foreach(target meteor_dla_live meteor_dla_replay meteor_dla_read)
  target_include_directories(${target} PRIVATE ${TRT_INCLUDE} ${OpenCV_INCLUDE_DIRS}
    ../cpp ${METEOR_LIVE_DIR}/include ${METEOR_LIVE_DIR}/src)
  target_link_libraries(${target} PRIVATE CUDA::cudart ${OpenCV_LIBS}
    OpenSSL::Crypto ZLIB::ZLIB Threads::Threads ${CMAKE_DL_LIBS} rt)
  target_compile_options(${target} PRIVATE -Wall -Wextra -Wpedantic)
endforeach()
target_link_libraries(meteor_dla_live PRIVATE ${TRT_LIB} ${TRT_PLUGIN})
install(TARGETS meteor_dla_live meteor_dla_replay meteor_dla_read RUNTIME DESTINATION bin)
enable_testing()
add_executable(teaching_decode_test tests/teaching_decode_test.cpp ../cpp/decode.cpp)
target_include_directories(teaching_decode_test PRIVATE ../cpp)
add_test(NAME teaching_decode COMMAND teaching_decode_test)
# Test-only, opt-in build against a read-only snapshot of the original renderer.
# The teaching executable above never links this reference implementation.
set(METEOR_REFERENCE_RENDER_DIR "" CACHE PATH "Unchanged original deploy/cpp snapshot for parity")
if(METEOR_REFERENCE_RENDER_DIR)
  add_executable(meteor_render_parity tests/render_parity_main.cpp
    ${METEOR_REFERENCE_RENDER_DIR}/render.cpp ${METEOR_REFERENCE_RENDER_DIR}/viz.cpp
    ${METEOR_REFERENCE_RENDER_DIR}/decode.cpp)
  target_include_directories(meteor_render_parity PRIVATE ${METEOR_REFERENCE_RENDER_DIR}
    ${CMAKE_CURRENT_SOURCE_DIR} ${TRT_INCLUDE} ${OpenCV_INCLUDE_DIRS})
  target_link_libraries(meteor_render_parity PRIVATE ${TRT_LIB} CUDA::cudart ${OpenCV_LIBS}
    OpenSSL::Crypto ZLIB::ZLIB Threads::Threads ${CMAKE_DL_LIBS})
endif()
add_executable(live_contract_test tests/live_contract_test.cpp)
target_include_directories(live_contract_test PRIVATE ${METEOR_LIVE_DIR}/src
  ${METEOR_LIVE_DIR}/include ${CMAKE_CURRENT_SOURCE_DIR})
target_link_libraries(live_contract_test PRIVATE CUDA::cudart OpenSSL::Crypto)
add_test(NAME live_contract COMMAND live_contract_test)
