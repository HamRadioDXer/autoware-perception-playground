#!/usr/bin/env bash
set -euo pipefail

workspace="${ATP_ROBOSENSE_WORKSPACE:-/home/jetson/teaching-platform/vendor/robosense_lidar}"
pid_file="$workspace/log/runtime/driver.pid"
if [[ ! -f "$pid_file" ]]; then
  echo "Teaching-platform RoboSense driver is not running"
  exit 0
fi
pid="$(cat "$pid_file" 2>/dev/null || true)"
if [[ ! "$pid" =~ ^[0-9]+$ ]] || ! kill -0 "$pid" 2>/dev/null; then
  rm -f "$pid_file"
  echo "Removed stale RoboSense pid file"
  exit 0
fi
cwd="$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)"
if [[ "$cwd" != "$workspace" ]]; then
  echo "Refusing to stop pid $pid: process does not belong to $workspace" >&2
  exit 1
fi
# Background mode records the driver node itself, so one signal reaches it.
# Foreground classroom use remains controlled by Ctrl+C in ros2 launch.
kill -INT "$pid"
for _ in {1..50}; do
  kill -0 "$pid" 2>/dev/null || break
  sleep 0.1
done
if kill -0 "$pid" 2>/dev/null; then
  echo "RoboSense driver did not stop after SIGINT" >&2
  exit 1
fi
rm -f "$pid_file"
echo "Teaching-platform RoboSense driver stopped"
