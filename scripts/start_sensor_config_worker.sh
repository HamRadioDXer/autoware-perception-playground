#!/usr/bin/env bash
set -eo pipefail
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
platform_root="$(cd "$script_dir/.." && pwd)"
if [[ "${1:-}" == "--runtime" ]]; then
  shift
  if [[ $# -ne 3 ]]; then
    echo 'Expected configured Python, request JSON and result JSON' >&2
    exit 2
  fi
  if [[ ! -f /opt/ros/humble/setup.bash ]]; then
    echo 'ROS2 Humble runtime is required for EXP02 measured observations' >&2
    exit 2
  fi
  set +u
  source "$script_dir/runtime_environment.sh"
  atp_clear_native_environment
  source /opt/ros/humble/setup.bash
  ros_install="${ATP_ROS_INSTALL:-$platform_root/ros2_ws/install}"
  if [[ -f "$ros_install/setup.bash" ]]; then source "$ros_install/setup.bash"; fi
  export PYTHONUNBUFFERED=1
  exec "$1" "$platform_root/backend/app/sensor_config_runtime.py" --request "$2" --result "$3"
fi
export PYTHONPATH="$platform_root/backend${PYTHONPATH:+:$PYTHONPATH}"
worker_python="${APP_BACKEND_PYTHON:-$platform_root/.venv/bin/python}"
exec "$worker_python" -m app.sensor_config_worker "$@"
