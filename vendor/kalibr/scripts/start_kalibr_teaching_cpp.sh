#!/usr/bin/env bash
set -eo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
# ROS setup.bash 会引用尚未定义的 AMENT_* 变量，source 时不能开启 nounset
set +u
# A bundled desktop launch uses only this installation's native environment.
ATP_CLIENT_BUNDLE="$(cd "${WS_ROOT}/../.." && pwd)"
if [[ -f "${ATP_CLIENT_BUNDLE}/bundle.json" ]]; then
  export ATP_BUNDLE_ROOT="$ATP_CLIENT_BUNDLE"
  source "${ATP_BUNDLE_ROOT}/scripts/runtime_environment.sh"
  atp_clear_native_environment
fi
source /opt/ros/humble/setup.bash
if [[ -f "${WS_ROOT}/install/setup.bash" ]]; then
  source "${WS_ROOT}/install/setup.bash"
fi
set +u
if [[ -n "${ATP_BUNDLE_ROOT:-}" ]]; then
  export PYTHONPATH="${ATP_BUNDLE_ROOT}/var/native-python${PYTHONPATH:+:${PYTHONPATH}}"
fi
export MPLBACKEND=Agg
unset QT_PLUGIN_PATH
unset QT_QPA_PLATFORM_PLUGIN_PATH
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"
exec ros2 run kalibr_teaching_cpp kalibr_teaching_ui_cpp "$@"
