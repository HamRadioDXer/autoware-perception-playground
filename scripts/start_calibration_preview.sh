#!/usr/bin/env bash
set -euo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$platform_dir"
backend_python="${APP_BACKEND_PYTHON:-$platform_dir/.venv/bin/python}"
preview_config=$(PYTHONPATH="$platform_dir/backend" "$backend_python" - <<'PY'
import json,re,yaml
from app.config import exp04_runtime_cameras,get_settings,load_yaml
s=get_settings(); course=load_yaml(s.rule_file('EXP04')); cameras=exp04_runtime_cameras(s,course['cameras'])
if any(not re.fullmatch(r'[a-zA-Z0-9_-]+',c['id']) for c in cameras): raise ValueError('Unsafe camera id')
root=s.data_root/'calibration'/'previews';root.mkdir(parents=True,exist_ok=True)
(root/'channels.json').write_text(json.dumps({c['id']:{k:c[k] for k in ('topic','msg_type')} for c in cameras}))
config={'/**':{'ros__parameters':{'camera_ids':[c['id'] for c in cameras], 'camera_topics':[c['topic'] for c in cameras],
 'camera_source_types':[c['msg_type'] for c in cameras],'require_six_cameras':False,'output_directory':str(root.resolve()),
 'max_fps':5.,'output_width':640,'output_height':360,'jpeg_quality':80,'timeout_ms':2000}}}
path=root/'gateway.yaml';path.write_text(yaml.safe_dump(config));print(path)
PY
)
set +u
source /opt/ros/humble/setup.bash
source "${ATP_ROS_INSTALL:-$platform_dir/ros2_ws/install}/setup.bash"
set -u
preview_prefix="$(ros2 pkg prefix teaching_preview_gateway)"
exec "$preview_prefix/lib/teaching_preview_gateway/teaching_preview_gateway_node" --ros-args --params-file "$preview_config" -r __node:=exp04_preview -r /teaching/previews/status:=/teaching/exp04/previews/status
