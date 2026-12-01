#!/usr/bin/env bash
set -eo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ "${1:-}" == --runtime && $# -eq 5 ]] || exit 2
RUNTIME_PYTHON="$2"
FAST_WORKSPACE="$3"
REQUEST_JSON="$4"
RESULT_JSON="$5"
source "${SCRIPT_DIR}/runtime_environment.sh"
atp_clear_native_environment
source /opt/ros/humble/setup.bash
source "${FAST_WORKSPACE}/install/setup.bash"
export FAST_CALIB_TEACHING_EXECUTABLE="${FAST_WORKSPACE}/install/fast_calib/lib/fast_calib/fast_calib_teaching"
export QT_QPA_PLATFORM=offscreen
export PYTHONUNBUFFERED=1
# ROS Humble and the C++ detector use Ubuntu's OpenCV contrib build (ArUco).
# User/local pip opencv-python builds can shadow it and omit the contrib modules.
export PYTHONNOUSERSITE=1
export PYTHONPATH="${SCRIPT_DIR}/../backend:/usr/lib/python3/dist-packages${PYTHONPATH:+:${PYTHONPATH}}"
unset QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
exec "$RUNTIME_PYTHON" -m app.lidar_camera_runtime --request "$REQUEST_JSON" --result "$RESULT_JSON"
