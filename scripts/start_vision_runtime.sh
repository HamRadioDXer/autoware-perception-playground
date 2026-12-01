#!/usr/bin/env bash
set -euo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
vision_python="${APP_VISION_PYTHON:-/home/wk/wk/yolo26/.venv-ultralytics/bin/python}"
export PYTHONPATH="$platform_dir/backend"
export PYTHONNOUSERSITE=1
export PYTHONUNBUFFERED=1
export YOLO_AUTOINSTALL=false
export YOLO_OFFLINE=true
export YOLO_CONFIG_DIR="${APP_VISION_CACHE_ROOT:-$platform_dir/data/vision-runtime-cache}/ultralytics"
export MPLCONFIGDIR="${APP_VISION_CACHE_ROOT:-$platform_dir/data/vision-runtime-cache}/matplotlib"
export OMP_NUM_THREADS=2
export OPENBLAS_NUM_THREADS=2
export OPENCV_IO_MAX_IMAGE_PIXELS=40000000
mkdir -p "$YOLO_CONFIG_DIR" "$MPLCONFIGDIR"
# Seed display fonts locally. The framework otherwise tries to download Arial.
mkdir -p "$YOLO_CONFIG_DIR/Ultralytics"
if [[ ! -f "$YOLO_CONFIG_DIR/Ultralytics/Arial.ttf" ]]; then
  cp /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf "$YOLO_CONFIG_DIR/Ultralytics/Arial.ttf"
fi
if [[ ! -f "$YOLO_CONFIG_DIR/Ultralytics/Arial.Unicode.ttf" ]]; then
  cp /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc "$YOLO_CONFIG_DIR/Ultralytics/Arial.Unicode.ttf"
fi
# Persist settings before the runtime imports module-level WEIGHTS_DIR constants.
"$vision_python" - <<'PY'
import os
from pathlib import Path
from ultralytics import settings
root = Path(os.environ["YOLO_CONFIG_DIR"]).parent
settings.update({"weights_dir": os.environ.get("APP_VISION_MODEL_ROOT", "/home/wk/wk/yolo26/weights/ultralytics"),
                 "datasets_dir": str(root / "datasets"), "runs_dir": str(root / "runs"), "sync": False,
                 "clearml": False, "comet": False, "dvc": False, "mlflow": False, "raytune": False,
                 "tensorboard": False, "wandb": False})
PY
exec "$vision_python" -m app.vision_runtime "$@"
