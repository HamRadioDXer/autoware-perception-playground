#!/usr/bin/env bash
set -eo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLATFORM_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ "${1:-}" == "--runtime" ]]; then
  shift
  if [[ $# -ne 4 ]]; then
    echo 'Expected configured Python, Kalibr workspace, request JSON, result JSON' >&2
    exit 2
  fi
  RUNTIME_PYTHON="$1"
  KALIBR_WORKSPACE="$2"
  REQUEST_JSON="$3"
  RESULT_JSON="$4"
  if [[ ! -f /opt/ros/humble/setup.bash || ! -f "${KALIBR_WORKSPACE}/install/setup.bash" ]]; then
    echo 'ROS Humble or configured Kalibr install/setup.bash is missing' >&2
    exit 2
  fi
  set +u
  source "${SCRIPT_DIR}/runtime_environment.sh"
  atp_clear_native_environment
  source /opt/ros/humble/setup.bash
  source "${KALIBR_WORKSPACE}/install/setup.bash"
  # Use the configured workspace's Python sources together with its compiled
  # extension modules; this also picks up the report view/timestamp correction.
  export PYTHONPATH="${KALIBR_WORKSPACE}/aslam_offline_calibration/kalibr/python${PYTHONPATH:+:${PYTHONPATH}}"
  if [[ -n "${ATP_BUNDLE_ROOT:-}" ]]; then
    export PYTHONPATH="${ATP_BUNDLE_ROOT}/var/native-python:${PYTHONPATH}"
  fi
  export MPLBACKEND=Agg
  export QT_QPA_PLATFORM=offscreen
  export PYTHONUNBUFFERED=1
  unset QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
  exec "$RUNTIME_PYTHON" "${PLATFORM_ROOT}/backend/app/calibration_runtime.py" \
    --request "$REQUEST_JSON" --result "$RESULT_JSON"
fi

export PYTHONPATH="${PLATFORM_ROOT}/backend${PYTHONPATH:+:${PYTHONPATH}}"
WORKER_PYTHON="${APP_BACKEND_PYTHON:-${PLATFORM_ROOT}/.venv/bin/python}"
exec "$WORKER_PYTHON" -m app.calibration_worker "$@"
