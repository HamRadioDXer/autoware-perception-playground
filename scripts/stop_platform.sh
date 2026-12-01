#!/usr/bin/env bash
set -euo pipefail

platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$platform_dir/.env" ]]; then
  set -a; source "$platform_dir/.env"; set +a
fi
# Only our separate namespace, never camera-hub@*.service.
if [[ -f "$HOME/.config/systemd/user/atp-camera-media.service" ]]; then
  python3 "$platform_dir/deploy/camera_preview/control.py" stop
fi
runtime_dir="${ATP_RUNTIME_DIR:-/tmp/autonomous-teaching-platform}"
for name in capture-worker roster-worker sensor-config-worker perception-worker calibration-worker calibration-preview frontend backend capture-dispatcher selected-bag-manager bag-manager sensor-agent io-bridge preview-gateway lidar-preview nav680-adapter nav680-driver; do
  pid_file="$runtime_dir/$name.pid"
  [[ -s "$pid_file" ]] || continue
  pid="$(<"$pid_file")"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    # start_platform creates a dedicated session. Stop the ROS CLI and its child
    # together so a subsequent start cannot leave duplicate topic publishers.
    pgid="$(ps -o pgid= -p "$pid" | tr -d ' ')"
    if [[ "$pgid" == "$pid" ]]; then
      kill -TERM -- "-$pid"
    else
      kill -TERM "$pid"
    fi
    echo "stopping $name (PID $pid)"
  fi
  rm -f "$pid_file"
done
