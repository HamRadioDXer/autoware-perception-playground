if(_KALIBR_ROS2_CATKIN_SIMPLE_EXTRAS_INCLUDED_)
  return()
endif()
set(_KALIBR_ROS2_CATKIN_SIMPLE_EXTRAS_INCLUDED_ TRUE)

include(CMakeParseArguments)
include(GNUInstallDirs)
include(CTest)

find_package(Python3 REQUIRED COMPONENTS Interpreter Development)

if(NOT DEFINED BUILD_SHARED_LIBS)
  set(BUILD_SHARED_LIBS ON)
endif()

set(CATKIN_PACKAGE_LIB_DESTINATION lib)
set(CATKIN_PACKAGE_BIN_DESTINATION lib/${PROJECT_NAME})
set(CATKIN_PACKAGE_INCLUDE_DESTINATION include/${PROJECT_NAME})
set(CATKIN_PACKAGE_SHARE_DESTINATION share/${PROJECT_NAME})
set(CATKIN_GLOBAL_INCLUDE_DESTINATION include)
set(CATKIN_GLOBAL_PYTHON_DESTINATION lib/python${Python3_VERSION_MAJOR}.${Python3_VERSION_MINOR}/site-packages)
set(CATKIN_DEVEL_PREFIX ${CMAKE_BINARY_DIR})
set(CATKIN_ENABLE_TESTING ${BUILD_TESTING})

macro(kalibr_ros2_find_package_components)
  set(_catkin_libraries)
  set(_catkin_include_dirs)
  set(_catkin_depends)

  foreach(_dep ${ARGN})
    find_package(${_dep} REQUIRED)
    list(APPEND _catkin_depends ${_dep})

    if(DEFINED ${_dep}_LIBRARIES AND NOT "${${_dep}_LIBRARIES}" STREQUAL "")
      list(APPEND _catkin_libraries ${${_dep}_LIBRARIES})
    else()
      set(_dep_library)
      if(DEFINED ${_dep}_DIR)
        get_filename_component(_dep_prefix "${${_dep}_DIR}/../../.." ABSOLUTE)
        find_library(_dep_library NAMES ${_dep} PATHS "${_dep_prefix}/lib" NO_DEFAULT_PATH)
      endif()
      if(_dep_library)
        list(APPEND _catkin_libraries ${_dep_library})
      endif()
    endif()
    if(DEFINED ${_dep}_INCLUDE_DIRS AND NOT "${${_dep}_INCLUDE_DIRS}" STREQUAL "")
      list(APPEND _catkin_include_dirs ${${_dep}_INCLUDE_DIRS})
    elseif(DEFINED ${_dep}_DIR)
      get_filename_component(_dep_prefix "${${_dep}_DIR}/../../.." ABSOLUTE)
      if(IS_DIRECTORY "${_dep_prefix}/include")
        list(APPEND _catkin_include_dirs "${_dep_prefix}/include")
      endif()
    endif()
  endforeach()

  if(_catkin_libraries)
    list(REMOVE_DUPLICATES _catkin_libraries)
  endif()
  if(_catkin_include_dirs)
    list(REMOVE_DUPLICATES _catkin_include_dirs)
  endif()

  set(catkin_LIBRARIES ${_catkin_libraries})
  set(catkin_INCLUDE_DIRS ${_catkin_include_dirs})
  set(${PROJECT_NAME}_CATKIN_COMPONENTS ${_catkin_depends})
endmacro()

macro(catkin_package)
  cmake_parse_arguments(_CATKIN_PACKAGE
    ""
    ""
    "INCLUDE_DIRS;LIBRARIES;CATKIN_DEPENDS;DEPENDS;CFG_EXTRAS"
    ${ARGN})

  if(_CATKIN_PACKAGE_INCLUDE_DIRS)
    ament_export_include_directories(${_CATKIN_PACKAGE_INCLUDE_DIRS})
  endif()
  if(_CATKIN_PACKAGE_LIBRARIES)
    ament_export_libraries(${_CATKIN_PACKAGE_LIBRARIES})
  endif()
  if(_CATKIN_PACKAGE_CATKIN_DEPENDS)
    ament_export_dependencies(${_CATKIN_PACKAGE_CATKIN_DEPENDS})
  elseif(${PROJECT_NAME}_CATKIN_COMPONENTS)
    ament_export_dependencies(${${PROJECT_NAME}_CATKIN_COMPONENTS})
  endif()
  if(_CATKIN_PACKAGE_DEPENDS)
    ament_export_dependencies(${_CATKIN_PACKAGE_DEPENDS})
  endif()
  if(_CATKIN_PACKAGE_CFG_EXTRAS)
    foreach(_extra IN LISTS _CATKIN_PACKAGE_CFG_EXTRAS)
      if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/${_extra}")
        list(APPEND KALIBR_ROS2_CONFIG_EXTRAS "${CMAKE_CURRENT_SOURCE_DIR}/${_extra}")
      elseif(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/cmake/${_extra}")
        list(APPEND KALIBR_ROS2_CONFIG_EXTRAS "${CMAKE_CURRENT_SOURCE_DIR}/cmake/${_extra}")
      elseif(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/cmake/${_extra}.in")
        configure_file(
          "${CMAKE_CURRENT_SOURCE_DIR}/cmake/${_extra}.in"
          "${CMAKE_CURRENT_BINARY_DIR}/${_extra}"
          @ONLY
        )
        list(APPEND KALIBR_ROS2_CONFIG_EXTRAS "${CMAKE_CURRENT_BINARY_DIR}/${_extra}")
      else()
        list(APPEND KALIBR_ROS2_CONFIG_EXTRAS ${_extra})
      endif()
    endforeach()
  endif()
endmacro()

function(kalibr_ros2_ament_package)
  if(KALIBR_ROS2_CONFIG_EXTRAS)
    ament_package(CONFIG_EXTRAS ${KALIBR_ROS2_CONFIG_EXTRAS})
  else()
    ament_package()
  endif()
endfunction()

function(catkin_python_setup)
  foreach(_dir python src)
    if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/${_dir}")
      install(DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/${_dir}/"
        DESTINATION ${CATKIN_GLOBAL_PYTHON_DESTINATION}
        FILES_MATCHING
          PATTERN "*.py"
          PATTERN "__pycache__" EXCLUDE
      )
    endif()
  endforeach()
endfunction()

function(catkin_install_python)
  cmake_parse_arguments(_CATKIN_INSTALL_PYTHON "" "DESTINATION" "PROGRAMS" ${ARGN})
  if(NOT _CATKIN_INSTALL_PYTHON_DESTINATION)
    set(_CATKIN_INSTALL_PYTHON_DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION})
  endif()
  install(PROGRAMS ${_CATKIN_INSTALL_PYTHON_PROGRAMS}
    DESTINATION ${_CATKIN_INSTALL_PYTHON_DESTINATION}
  )
  install(PROGRAMS ${_CATKIN_INSTALL_PYTHON_PROGRAMS}
    DESTINATION bin
  )
endfunction()

function(catkin_add_gtest _target)
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(${_target} ${ARGN})
endfunction()

function(catkin_add_nosetests _path)
  get_filename_component(_test_name "${_path}" NAME_WE)
  add_test(NAME ${PROJECT_NAME}_${_test_name}
    COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/${_path}
  )
endfunction()

function(add_python_export_library TARGET_NAME PYTHON_MODULE_DIRECTORY)
  get_filename_component(_tmp "${PYTHON_MODULE_DIRECTORY}/placeholder.txt" PATH)
  get_filename_component(_python_package_name "${_tmp}.txt" NAME_WE)

  find_package(Python3 REQUIRED COMPONENTS Interpreter Development)
  execute_process(
    COMMAND "${Python3_EXECUTABLE}" -c "import numpy; print(numpy.get_include())"
    OUTPUT_VARIABLE _numpy_include
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET
  )

  set(_boost_python_components
    python${Python3_VERSION_MAJOR}${Python3_VERSION_MINOR}
    python${Python3_VERSION_MAJOR}
    python
  )
  unset(_boost_python_found)
  foreach(_boost_component IN LISTS _boost_python_components)
    find_package(Boost QUIET COMPONENTS ${_boost_component})
    if(Boost_FOUND)
      set(_boost_python_found TRUE)
      break()
    endif()
  endforeach()
  if(NOT _boost_python_found)
    message(FATAL_ERROR "Could not find a Boost.Python component for Python ${Python3_VERSION}")
  endif()

  add_library(${TARGET_NAME} SHARED ${ARGN})
  target_include_directories(${TARGET_NAME} PRIVATE ${Python3_INCLUDE_DIRS})
  if(_numpy_include)
    target_include_directories(${TARGET_NAME} PRIVATE ${_numpy_include})
  endif()
  target_link_libraries(${TARGET_NAME}
    ${Python3_LIBRARIES}
    ${Boost_LIBRARIES}
    ${catkin_LIBRARIES}
  )

  install(TARGETS ${TARGET_NAME}
    ARCHIVE DESTINATION ${CATKIN_GLOBAL_PYTHON_DESTINATION}/${_python_package_name}
    LIBRARY DESTINATION ${CATKIN_GLOBAL_PYTHON_DESTINATION}/${_python_package_name}
    RUNTIME DESTINATION ${CATKIN_GLOBAL_PYTHON_DESTINATION}/${_python_package_name}
  )
endfunction()

macro(catkin_simple)
  set(${PROJECT_NAME}_TARGETS)
  set(${PROJECT_NAME}_LIBRARIES)
  if(NOT TARGET ${PROJECT_NAME}_package)
    add_custom_target(${PROJECT_NAME}_package)
  endif()
endmacro()

macro(cs_add_targets_to_package)
  add_dependencies(${PROJECT_NAME}_package ${ARGN})
  list(APPEND ${PROJECT_NAME}_TARGETS ${ARGN})
endmacro()

macro(cs_add_executable _target)
  cmake_parse_arguments(_CS_ADD_EXECUTABLE "NO_AUTO_LINK;NO_AUTO_DEP" "" "" ${ARGN})
  add_executable(${_target} ${_CS_ADD_EXECUTABLE_UNPARSED_ARGUMENTS})
  if(NOT _CS_ADD_EXECUTABLE_NO_AUTO_LINK)
    target_link_libraries(${_target} ${catkin_LIBRARIES})
  endif()
  cs_add_targets_to_package(${_target})
endmacro()

macro(cs_add_library _target)
  cmake_parse_arguments(_CS_ADD_LIBRARY "NO_AUTO_LINK;NO_AUTO_DEP;NO_AUTO_EXPORT" "" "" ${ARGN})
  add_library(${_target} ${_CS_ADD_LIBRARY_UNPARSED_ARGUMENTS})
  if(NOT _CS_ADD_LIBRARY_NO_AUTO_LINK)
    target_link_libraries(${_target} ${catkin_LIBRARIES})
  endif()
  if(NOT _CS_ADD_LIBRARY_NO_AUTO_EXPORT)
    list(APPEND ${PROJECT_NAME}_LIBRARIES ${_target})
  endif()
  cs_add_targets_to_package(${_target})
endmacro()

macro(cs_install)
  install(TARGETS ${${PROJECT_NAME}_TARGETS} ${ARGN}
    ARCHIVE DESTINATION ${CATKIN_PACKAGE_LIB_DESTINATION}
    LIBRARY DESTINATION ${CATKIN_PACKAGE_LIB_DESTINATION}
    RUNTIME DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION}
  )
  if(IS_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/include")
    install(DIRECTORY include/
      DESTINATION ${CATKIN_GLOBAL_INCLUDE_DESTINATION}
      FILES_MATCHING PATTERN "*.h" PATTERN "*.hpp"
    )
  endif()
endmacro()

macro(cs_install_scripts)
  install(PROGRAMS ${ARGN} DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION})
endmacro()

macro(cs_export)
  cmake_parse_arguments(_CS_EXPORT
    ""
    ""
    "INCLUDE_DIRS;LIBRARIES;CATKIN_DEPENDS;DEPENDS;CFG_EXTRAS"
    ${ARGN})
  catkin_package(
    INCLUDE_DIRS include ${_CS_EXPORT_INCLUDE_DIRS}
    LIBRARIES ${${PROJECT_NAME}_LIBRARIES} ${_CS_EXPORT_LIBRARIES}
    CATKIN_DEPENDS ${_CS_EXPORT_CATKIN_DEPENDS}
    DEPENDS ${_CS_EXPORT_DEPENDS}
    CFG_EXTRAS ${_CS_EXPORT_CFG_EXTRAS}
  )
endmacro()
