cmake_minimum_required(VERSION 3.8)
project(ethz_apriltag2)

add_definitions(-fPIC -O3)

find_package(ament_cmake REQUIRED)
find_package(catkin_simple REQUIRED)
kalibr_ros2_find_package_components()
find_package(Eigen3 REQUIRED)
find_package(OpenCV REQUIRED)

catkin_package(
  INCLUDE_DIRS include ${EIGEN3_INCLUDE_DIRS}
  LIBRARIES ${PROJECT_NAME}
)

include_directories(include ${EIGEN3_INCLUDE_DIRS} ${catkin_INCLUDE_DIRS})

#library
file(GLOB SOURCE_FILES "src/*.cc")
add_library(${PROJECT_NAME}  ${SOURCE_FILES})
target_link_libraries(${PROJECT_NAME} ${OpenCV_LIBS} ${catkin_LIBRARIES})

#demo
if(NOT APPLE)
  find_path(LIBV4L2_INCLUDE_DIR libv4l2.h)
  find_library(LIBV4L2_LIBRARY v4l2)
  if(LIBV4L2_INCLUDE_DIR AND LIBV4L2_LIBRARY)
    add_executable(apriltags_demo src/example/apriltags_demo.cpp src/example/Serial.cpp)
    target_include_directories(apriltags_demo PRIVATE ${LIBV4L2_INCLUDE_DIR})
    target_link_libraries(apriltags_demo ${PROJECT_NAME} ${LIBV4L2_LIBRARY})
  endif()
endif()

##################
## Installation ##
##################

install(TARGETS ${PROJECT_NAME}
  ARCHIVE DESTINATION ${CATKIN_PACKAGE_LIB_DESTINATION}
  LIBRARY DESTINATION ${CATKIN_PACKAGE_LIB_DESTINATION}
  RUNTIME DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION}
)

## Mark cpp header files for installation
install(DIRECTORY include/
  DESTINATION ${CATKIN_GLOBAL_INCLUDE_DESTINATION}
)

kalibr_ros2_ament_package()
