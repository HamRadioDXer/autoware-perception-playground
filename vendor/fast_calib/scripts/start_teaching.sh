#!/usr/bin/env bash
set -eo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# A bundled desktop launch uses only this installation's native environment.
ATP_CLIENT_BUNDLE="$(cd "${ROOT_DIR}/../.." && pwd)"
if [[ -f "${ATP_CLIENT_BUNDLE}/bundle.json" ]]; then
  export ATP_BUNDLE_ROOT="$ATP_CLIENT_BUNDLE"
  source "${ATP_BUNDLE_ROOT}/scripts/runtime_environment.sh"
  atp_clear_native_environment
fi
source /opt/ros/humble/setup.bash
source "${ROOT_DIR}/install/setup.bash"
unset QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"
exec /usr/bin/python3 "${ROOT_DIR}/scripts/fast_calib_gui.py" "$@"
