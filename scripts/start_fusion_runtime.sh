#!/usr/bin/env bash
set -eo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$platform_dir/scripts/runtime_environment.sh"
atp_source_native_environment "$platform_dir"
source "$platform_dir/fusion_ws/install/setup.bash"
export PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1 ROS_LOCALHOST_ONLY=1 ROS_DOMAIN_ID=88 OMP_NUM_THREADS=2
export PYTHONPATH="$platform_dir/backend:/usr/lib/python3/dist-packages${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m app.fusion_runtime "$@"
