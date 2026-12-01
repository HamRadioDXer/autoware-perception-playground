#!/usr/bin/env bash
set -eo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$platform_dir/scripts/runtime_environment.sh"
atp_source_native_environment "$platform_dir"
export PYTHONNOUSERSITE=1
export PYTHONUNBUFFERED=1
export ROS_LOCALHOST_ONLY=1
export ROS_DOMAIN_ID=86
export OMP_NUM_THREADS=2
export PYTHONPATH="$platform_dir/backend:/usr/lib/python3/dist-packages${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -m "${APP_PERCEPTION_RUNTIME_MODULE:-app.perception_runtime}" "$@"
