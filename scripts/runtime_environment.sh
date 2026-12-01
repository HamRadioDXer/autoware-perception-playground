#!/usr/bin/env bash
# Shared native environment. A source bundle must not inherit a vehicle overlay.
atp_clear_native_environment() {
  if [[ -n "${ATP_BUNDLE_ROOT:-}" ]]; then
    unset AMENT_PREFIX_PATH CMAKE_PREFIX_PATH COLCON_PREFIX_PATH PYTHONPATH LD_LIBRARY_PATH
    export PYTHONNOUSERSITE=1 ENABLE_AGNOCAST=0
    export PATH="/usr/local/cuda/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
  fi
}

atp_source_native_environment() {
  local atp_root="$1"
  atp_clear_native_environment
  if [[ -n "${ATP_BUNDLE_ROOT:-}" ]]; then
    export APP_PERCEPTION_AUTOWARE_ROOT="${APP_PERCEPTION_AUTOWARE_ROOT:-$ATP_BUNDLE_ROOT/vendor_ros_ws}"
  fi
  source /opt/ros/humble/setup.bash
  source "${APP_PERCEPTION_AUTOWARE_ROOT:-/home/wk/autoware}/install/setup.bash"
  if [[ -f "$atp_root/perception_ws/install/setup.bash" ]]; then
    source "$atp_root/perception_ws/install/setup.bash"
  fi
}
