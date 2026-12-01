#!/usr/bin/env bash
set -eo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
aw_root="${APP_PERCEPTION_AUTOWARE_ROOT:-/home/wk/autoware}"
source /opt/ros/humble/setup.bash
source "$aw_root/install/setup.bash"
# Keep the installed vehicle workspace unchanged. Copy only this package to a teaching overlay.
python3 - "$aw_root" "$platform_dir" <<'PY'
from pathlib import Path
import shutil,sys
source=Path(sys.argv[1])/'src/universe/autoware_universe/perception/autoware_lidar_centerpoint'
target=Path(sys.argv[2])/'perception_ws/src/autoware_lidar_centerpoint'
if not target.exists(): shutil.copytree(source,target)
p=target/'lib/centerpoint_trt.cpp'
s=p.read_text().replace('std::srand(std::time(nullptr));','std::srand(0); // EXP06: fixed teaching seed')
s=s.replace('std::rand() % config_.cloud_capacity_','0 /* EXP06: stable offset per frame */')
p.write_text(s)
PY
cd "$platform_dir/perception_ws"
MAKEFLAGS=-j2 colcon build --parallel-workers 1 --packages-select autoware_lidar_centerpoint teaching_perception_adapter --allow-overriding autoware_lidar_centerpoint --cmake-args -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
