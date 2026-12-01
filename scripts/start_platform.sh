#!/usr/bin/env bash
set -euo pipefail

platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$platform_dir"

if [[ -f "$platform_dir/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$platform_dir/.env"
  set +a
fi

# Teaching ROS traffic is an implementation detail of this host.  The web
# application is the classroom boundary; DDS discovery and samples must not
# be advertised to other computers on the laboratory LAN.
export ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}"

# Resolve runtime ownership after reading the deployment configuration.
runtime_dir="${ATP_RUNTIME_DIR:-/tmp/autonomous-teaching-platform}"
mkdir -p "$runtime_dir"

nav680_enabled="${ATP_START_NAV680:-false}"
nav680_serial="${APP_NAV680_SERIAL_PORT:-/dev/ttyUSB0}"
nav680_baud="${APP_NAV680_BAUD_RATE:-460800}"
if [[ "$nav680_enabled" == "true" ]]; then
  if [[ ! "$nav680_serial" =~ ^/dev/tty[A-Za-z0-9._-]+$ ]]; then
    echo "Invalid APP_NAV680_SERIAL_PORT: $nav680_serial" >&2; exit 1
  fi
  if [[ ! "$nav680_baud" =~ ^(115200|460800|921600)$ ]]; then
    echo "Invalid APP_NAV680_BAUD_RATE: $nav680_baud" >&2; exit 1
  fi
fi

start_one() {
  local name="$1"
  shift
  local pid_file="$runtime_dir/$name.pid"
  if [[ -s "$pid_file" ]] && kill -0 "$(<"$pid_file")" 2>/dev/null; then
    echo "$name already running (PID $(<"$pid_file"))"
    return
  fi
  # Detach long-lived services from the invoking terminal/desktop command.
  # Otherwise closing that command can also terminate the API and worker.
  local child_pid
  child_pid=$(python3 - "$runtime_dir/$name.log" "$@" <<'PY'
import subprocess, sys
with open(sys.argv[1], 'ab', buffering=0) as log:
    child = subprocess.Popen(sys.argv[2:], stdin=subprocess.DEVNULL,
                             stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True, close_fds=True)
print(child.pid)
PY
  )
  printf '%s\n' "$child_pid" >"$pid_file"
  echo "started $name (PID $child_pid)"
}

if [[ "${ATP_START_ROS:-true}" == "true" ]]; then
  # ROS setup scripts read optional environment variables and are not nounset-safe.
  set +u
  # shellcheck disable=SC1091
  source /opt/ros/humble/setup.bash
  ros_install="${ATP_ROS_INSTALL:-$platform_dir/ros2_ws/install}"
  if [[ -f "$ros_install/setup.bash" ]]; then
    # shellcheck disable=SC1090
    source "$ros_install/setup.bash"
    set -u
    if [[ "${ATP_START_IO_BRIDGE:-true}" == "true" ]]; then
      io_bridge_args=(ros2 run teaching_sensor_agent teaching_io_bridge_node \
        --ros-args --params-file "$platform_dir/ros2_ws/src/teaching_sensor_agent/config/io_bridge.yaml" \
        -p can_enabled:="${ATP_IO_CAN_ENABLED:-true}")
      if [[ "$nav680_enabled" == "true" ]]; then
        io_bridge_args+=(-p "serial_devices:=[$nav680_serial]" -p "serial_diagnostic_names:=[serial/$nav680_serial]")
      fi
      start_one io-bridge "${io_bridge_args[@]}"
    fi
    sensor_agent_args=(ros2 run teaching_sensor_agent teaching_sensor_agent_node \
      --ros-args --params-file "$platform_dir/ros2_ws/src/teaching_sensor_agent/config/sensors.yaml" \
      -p snapshot_path:="${APP_AGENT_SNAPSHOT_PATH:-/tmp/teaching_sensor_agent/status.json}")
    if [[ "$nav680_enabled" == "true" ]]; then
      sensor_agent_args+=(-p "serial_devices:=[$nav680_serial]" -p "serial_diagnostic_names:=[serial/$nav680_serial]")
    fi
    start_one sensor-agent "${sensor_agent_args[@]}"
    start_one bag-manager ros2 run teaching_bag_manager teaching_bag_manager_node \
      --ros-args --params-file "$platform_dir/ros2_ws/src/teaching_bag_manager/config/capture.yaml" \
      -p root_directory:="$platform_dir/data/experiments" \
      -p job_root:="${APP_BAG_JOB_ROOT:-/tmp/teaching_bag_manager}" \
      -p allowed_output_root:="$platform_dir/data/experiments"
    "${APP_BACKEND_PYTHON:-$platform_dir/.venv/bin/python}" "$platform_dir/scripts/prepare_capture_catalogue.py"
    start_one selected-bag-manager ros2 run teaching_bag_manager teaching_selected_capture_node \
      --ros-args --params-file "${APP_BAG_JOB_ROOT:-/tmp/teaching_bag_manager}/selected-capture-parameters.json" \
      -p job_root:="${APP_BAG_JOB_ROOT:-/tmp/teaching_bag_manager}" \
      -p allowed_output_root:="$platform_dir/data/experiments"
    start_one capture-dispatcher /usr/bin/python3 "$platform_dir/ros2_ws/src/teaching_bag_manager/selected_capture_dispatcher.py" \
      --job-root "${APP_BAG_JOB_ROOT:-/tmp/teaching_bag_manager}"
    start_one preview-gateway ros2 run teaching_preview_gateway teaching_preview_gateway_node \
      --ros-args --params-file "$platform_dir/ros2_ws/src/teaching_preview_gateway/config/previews.yaml" \
      -p output_directory:="${APP_PREVIEW_ROOT:-/tmp/autonomous_teaching_platform/previews}"
    if [[ "${APP_LIDAR_PREVIEW_ENABLED:-false}" == "true" ]]; then
      start_one lidar-preview /usr/bin/python3 "$platform_dir/deploy/lidar_preview/bridge.py" \
        --topic "${APP_LIDAR_PREVIEW_TOPIC:-/rslidar_points}" \
        --output "${APP_LIDAR_PREVIEW_ROOT:-$platform_dir/var/lidar-preview}" \
        --max-points "${APP_LIDAR_PREVIEW_MAX_POINTS:-12000}" \
        --max-hz "${APP_LIDAR_PREVIEW_MAX_HZ:-8}"
    fi
    if [[ "${ATP_START_NAV680:-false}" == "true" ]]; then
      nav680_setup="$platform_dir/vendor/nav680_ros2/install/setup.bash"
      if [[ ! -f "$nav680_setup" ]]; then
        echo "NAV680 install is missing: run the NAV680 build first" >&2
        exit 1
      fi
      start_one nav680-driver /bin/bash --noprofile --norc -c \
        'source /opt/ros/humble/setup.bash; source "$1"; exec ros2 run nav680_ros2 talker --ros-args -p serial_port:="$2" -p baud_rate:="$3" -p frame_id:="nav680_link" -p imu_topic:="/nav680_data"' \
        _ "$nav680_setup" "$nav680_serial" "$nav680_baud"
      start_one nav680-adapter /bin/bash --noprofile --norc -c \
        'source /opt/ros/humble/setup.bash; source "$1"; exec ros2 run nav680_ros2 nav_adapter --ros-args -p source_topic:="/nav680_data" -p imu_topic:="/sensing/imu/imu_data" -p fix_topic:="/rtk_nav_fix_data"' \
        _ "$nav680_setup"
    fi
  else
    set -u
    echo "ROS install not found at $ros_install; starting Web services with device state UNKNOWN"
  fi
fi

if [[ "${APP_CAMERA_PREVIEW_PROVIDER:-ros_jpeg}" == "hub_webrtc" ]]; then
  python3 "$platform_dir/deploy/camera_preview/control.py" check
  python3 "$platform_dir/deploy/camera_preview/control.py" start
fi

backend_python="${APP_BACKEND_PYTHON:-$platform_dir/.venv/bin/python}"
if [[ ! -x "$backend_python" ]]; then backend_python=python3; fi
start_one backend "$backend_python" -m uvicorn app.main:app \
  --app-dir "$platform_dir/backend" --host "${ATP_API_HOST:-127.0.0.1}" --port "${ATP_API_PORT:-8000}"

if [[ "${ATP_START_CALIBRATION:-true}" == "true" ]]; then
  # Wait for the backend to initialize development tables before the worker polls.
  for attempt in {1..30}; do
    if "$backend_python" -c 'import urllib.request,os; urllib.request.urlopen("http://127.0.0.1:"+os.getenv("ATP_API_PORT","8000")+"/health", timeout=1)' >/dev/null 2>&1; then break; fi
    sleep 1
  done
  start_one calibration-worker env APP_BACKEND_PYTHON="$backend_python" bash "$platform_dir/scripts/start_calibration_worker.sh"
  if [[ "${ATP_START_CALIBRATION_PREVIEW:-true}" == "true" ]]; then
    start_one calibration-preview env APP_BACKEND_PYTHON="$backend_python" bash "$platform_dir/scripts/start_calibration_preview.sh"
  fi
fi

if [[ "${ATP_START_PERCEPTION:-true}" == "true" ]]; then
  for attempt in {1..30}; do
    if "$backend_python" -c 'import urllib.request,os; urllib.request.urlopen("http://127.0.0.1:"+os.getenv("ATP_API_PORT","8000")+"/health", timeout=1)' >/dev/null 2>&1; then break; fi
    sleep 1
  done
  start_one perception-worker env PYTHONPATH="$platform_dir/backend" "$backend_python" -m app.perception_worker
fi

if [[ "${ATP_START_SENSOR_CONFIG:-true}" == "true" ]]; then
  for attempt in {1..30}; do
    if "$backend_python" -c 'import urllib.request,os; urllib.request.urlopen("http://127.0.0.1:"+os.getenv("ATP_API_PORT","8000")+"/health", timeout=1)' >/dev/null 2>&1; then break; fi
    sleep 1
  done
  start_one sensor-config-worker env APP_BACKEND_PYTHON="$backend_python" bash "$platform_dir/scripts/start_sensor_config_worker.sh"
fi

start_one roster-worker env PYTHONPATH="$platform_dir/backend" "$backend_python" -m app.roster_worker
start_one capture-worker env PYTHONPATH="$platform_dir/backend" "$backend_python" -m app.capture_worker

if [[ "${ATP_START_FRONTEND:-true}" == "true" ]]; then
  if [[ -d "$platform_dir/frontend/node_modules" ]]; then
    start_one frontend npm --prefix "$platform_dir/frontend" run dev -- --host "${ATP_UI_HOST:-0.0.0.0}"
  else
    echo "frontend/node_modules is absent; run 'npm --prefix frontend install'"
  fi
fi

echo "logs and PID files: $runtime_dir"
