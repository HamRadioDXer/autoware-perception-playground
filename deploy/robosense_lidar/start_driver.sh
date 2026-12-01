#!/usr/bin/env bash
set -euo pipefail

workspace="${ATP_ROBOSENSE_WORKSPACE:-/home/jetson/teaching-platform/vendor/robosense_lidar}"
export ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}"
mode="${1:-foreground}"
runtime_dir="$workspace/log/runtime"
pid_file="$runtime_dir/driver.pid"

if [[ ! -f "$workspace/install/setup.bash" ]]; then
  echo "RoboSense workspace is not built: $workspace" >&2
  exit 1
fi
if [[ "$mode" != "foreground" && "$mode" != "background" ]]; then
  echo "usage: $0 [foreground|background]" >&2
  exit 2
fi

mkdir -p "$runtime_dir"
if [[ -f "$pid_file" ]]; then
  old_pid="$(cat "$pid_file" 2>/dev/null || true)"
  if [[ "$old_pid" =~ ^[0-9]+$ ]] && kill -0 "$old_pid" 2>/dev/null; then
    echo "RoboSense driver is already running (pid $old_pid)" >&2
    exit 1
  fi
  rm -f "$pid_file"
fi

for executable in /proc/[0-9]*/exe; do
  target="$(readlink -f "$executable" 2>/dev/null || true)"
  if [[ "$target" == */rslidar_sdk_node ]]; then
    echo "Another RoboSense node is already running. Stop it before starting the teaching-platform copy." >&2
    exit 1
  fi
done

if [[ "$mode" == "foreground" ]]; then
  cd "$workspace"
  source /opt/ros/humble/setup.bash
  source install/setup.bash
  exec ros2 launch rslidar_sdk humble_start.py
fi

log_file="$runtime_dir/driver-$(date +%Y%m%d-%H%M%S).log"
nohup setsid bash --noprofile --norc -c \
  "cd '$workspace' && source /opt/ros/humble/setup.bash && source install/setup.bash && export ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp && exec '$workspace/install/rslidar_sdk/lib/rslidar_sdk/rslidar_sdk_node' --ros-args -r __ns:=/rslidar_sdk" \
  >"$log_file" 2>&1 </dev/null &
pid=$!
echo "$pid" > "$pid_file"
sleep 2
if ! kill -0 "$pid" 2>/dev/null; then
  rm -f "$pid_file"
  echo "RoboSense driver failed to start; inspect $log_file" >&2
  exit 1
fi
echo "RoboSense driver started from $workspace (pid $pid)"
echo "log: $log_file"
