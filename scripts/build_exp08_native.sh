#!/usr/bin/env bash
set -eo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source /opt/ros/humble/setup.bash
source /home/wk/autoware/install/setup.bash
cd "$platform_dir/fusion_ws"
MAKEFLAGS=-j2 colcon build --executor sequential --packages-select teaching_multi_object_tracker teaching_fusion_adapter --cmake-args -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
