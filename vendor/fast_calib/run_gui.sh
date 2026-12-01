#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT_DIR}"

source_ros_setup() {
  local setup_file="$1"
  # colcon setup scripts may read unset variables such as COLCON_TRACE.
  # Keep this launcher strict, but relax nounset only while sourcing ROS envs.
  set +u
  # shellcheck disable=SC1090
  source "${setup_file}"
  set -u
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "[FAST-Calib2] python3 not found. Install Python 3 before launching the GUI." >&2
  exit 1
fi

if ! command -v ros2 >/dev/null 2>&1; then
  echo "[FAST-Calib2] ros2 not found. Source your ROS2 Humble environment first:" >&2
  echo "  source /opt/ros/humble/setup.bash" >&2
  exit 1
fi

if [ -f "${ROOT_DIR}/install/setup.bash" ]; then
  source_ros_setup "${ROOT_DIR}/install/setup.bash"
elif [ -f "${ROOT_DIR}/../install/setup.bash" ]; then
  source_ros_setup "${ROOT_DIR}/../install/setup.bash"
fi

python3 - <<'PY'
missing = []
for module in ("PyQt5", "yaml", "cv2", "numpy"):
    try:
        __import__(module)
    except Exception:
        missing.append(module)
if missing:
    print("[FAST-Calib2] Missing Python modules: " + ", ".join(missing))
    print("Install with: pip install -r scripts/requirements_gui.txt")
    raise SystemExit(1)
PY

if ! ros2 pkg prefix fast_calib >/dev/null 2>&1; then
  echo "[FAST-Calib2] ROS2 package fast_calib is not available." >&2
  echo "Build first: colcon build --packages-select fast_calib && source install/setup.bash" >&2
  exit 1
fi

exec python3 scripts/fast_calib_gui.py "${@}"
