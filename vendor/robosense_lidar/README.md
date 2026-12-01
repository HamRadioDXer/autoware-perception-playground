# RoboSense ROS2 vendor source

This directory contains the source-only teaching-platform copy of the
RoboSense ROS2 driver used by EXP01. The Jetson deployment builds it as an
independent colcon workspace at
`/home/jetson/teaching-platform/vendor/robosense_lidar`.

The import excludes the original workspace's `build`, `install`, `log` and ZIP
backup. `SOURCE_SHA256SUMS` records the imported source and
`COPY_SHA256SUMS` records the built vendor tree. CMake rewrites only
`rs_driverConfig.cmake` so its include directory points at the independent
vendor workspace; the other 313 files retain their source hashes. The upstream
license files remain inside both ROS2 packages. Runtime helpers are maintained
under `deploy/robosense_lidar` and copied to the workspace root during deployment.
