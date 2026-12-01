#!/usr/bin/env bash
set -eo pipefail

KALIBR_WS="${KALIBR_WS:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"

set +u
if [ -f /opt/ros/humble/setup.bash ]; then
  source /opt/ros/humble/setup.bash
fi
if [ -f "${KALIBR_WS}/install/setup.bash" ]; then
  source "${KALIBR_WS}/install/setup.bash"
fi
set +u

export MPLBACKEND=Agg
# OpenCV's Qt plugins conflict with PyQt5 — clear before launch
unset QT_PLUGIN_PATH
unset QT_QPA_PLATFORM_PLUGIN_PATH
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"

exec kalibr_teaching_ui "$@"
