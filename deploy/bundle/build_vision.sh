#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
mode="${1:---prebuilt}"
case "$mode" in --prebuilt|--source|--prepare-only) ;; *) echo "Unknown vision installation mode: $mode" >&2; exit 2 ;; esac
export PATH="/usr/local/cuda/bin:/usr/local/bin:/usr/bin:/bin"
export CUDA_HOME=/usr/local/cuda
export PYTHONNOUSERSITE=1
export YOLO_CONFIG_DIR="$root/var/vision-bootstrap/ultralytics"
export MPLCONFIGDIR="$root/var/vision-bootstrap/matplotlib"
export YOLO_AUTOINSTALL=false YOLO_OFFLINE=true
mkdir -p "$YOLO_CONFIG_DIR" "$MPLCONFIGDIR"
unset PYTHONPATH AMENT_PREFIX_PATH CMAKE_PREFIX_PATH COLCON_PREFIX_PATH
mkdir -p "$root/vendor" "$root/var/wheels"
if [[ -d "$root/var/pip-wheels" ]]; then
  export PIP_FIND_LINKS="$root/var/pip-wheels"
fi
python3 -m venv "$root/.venv-vision"
py="$root/.venv-vision/bin/python"
"$py" -m pip install 'pip==25.1.1' 'setuptools==75.8.0' 'wheel==0.45.1' 'cmake==3.31.6' 'ninja==1.11.1.4' \
  'numpy==1.26.4' 'PyYAML==6.0.2' 'typing_extensions==4.16.0' 'sympy==1.13.3' 'packaging==24.2' \
  'filelock==3.18.0' 'fsspec==2025.3.2' 'networkx==3.4.2' 'jinja2==3.1.6' 'pillow==11.1.0' \
  'astunparse==1.6.3' 'optree==0.15.0' 'psutil==7.0.0' 'requests==2.32.3' 'six==1.17.0'
if [[ "${1:-}" == --prepare-only ]]; then exit 0; fi
export PATH="$root/.venv-vision/bin:$PATH"
export MAX_JOBS=2 USE_CUDA=1 USE_CUDNN=1 USE_DISTRIBUTED=0 USE_NCCL=0 USE_MPI=0 BUILD_TEST=0
export TORCH_CUDA_ARCH_LIST=8.7
fetch() {
  local name="$1" version="$2"
  if [[ ! -f "$root/vendor/$name/setup.py" ]]; then
    echo "Missing bundled $name $version source; restore the source package before building" >&2
    exit 1
  fi
  if [[ -d "$root/vendor/$name/.git" ]]; then
    git -C "$root/vendor/$name" submodule sync --recursive
    git -C "$root/vendor/$name" submodule update --init --recursive --depth 1 --jobs 2
    git -C "$root/vendor/$name" rev-parse HEAD > "$root/var/wheels/$name.source-revision"
  fi
}
if [[ "$mode" == --source ]]; then
fetch pytorch v2.7.1
fetch vision v0.22.1
export PYTORCH_BUILD_VERSION=2.7.1 PYTORCH_BUILD_NUMBER=1
if ! compgen -G "$root/var/wheels/torch-2.7.1-*.whl" >/dev/null; then
  (cd "$root/vendor/pytorch" && "$py" setup.py bdist_wheel --dist-dir "$root/var/wheels")
fi
"$py" -m pip install "$root"/var/wheels/torch-2.7.1-*.whl
export BUILD_VERSION=0.22.1 FORCE_CUDA=1
if ! compgen -G "$root/var/wheels/torchvision-0.22.1-*.whl" >/dev/null; then
  (cd "$root/vendor/vision" && "$py" setup.py bdist_wheel --dist-dir "$root/var/wheels")
fi
"$py" -m pip install "$root"/var/wheels/torchvision-0.22.1-*.whl
torch_version=2.7.1
vision_version=0.22.1
else
  "$py" - <<'PY'
import platform, sys
assert platform.machine() == 'aarch64' and sys.version_info[:2] == (3,10), 'Pinned wheels require ARM64 / Python 3.10'
PY
  "$py" "$root/deploy/bundle/fetch_jetson_wheels.py" --directory "$root/var/wheels"
  "$py" -m pip install "$root/var/wheels/torch-2.8.0-cp310-cp310-linux_aarch64.whl" \
    "$root/var/wheels/torchvision-0.23.0-cp310-cp310-linux_aarch64.whl"
  torch_version=2.8.0
  vision_version=0.23.0
fi
export ATP_TORCH_VERSION="$torch_version" ATP_TORCHVISION_VERSION="$vision_version" ATP_VISION_INSTALL_MODE="$mode" ATP_BUNDLE_ROOT="$root"
printf 'torch==%s\ntorchvision==%s\n' "$torch_version" "$vision_version" > "$root/var/wheels/torch.constraints.txt"
if [[ ! -f "$root/vendor/ultralytics/pyproject.toml" ]]; then
  echo 'Bundled Ultralytics source is required' >&2; exit 1
fi
"$py" -m pip install -c "$root/deploy/bundle/vision.constraints.txt" -c "$root/var/wheels/torch.constraints.txt" "$root/vendor/ultralytics" \
  'numpy==1.26.4' 'scipy==1.15.3' 'onnx==1.22.0' 'onnxslim==0.1.96'
"$py" - <<'PY'
import json, os, platform
from pathlib import Path
import torch, torchvision, ultralytics
assert ultralytics.__version__=='8.4.146'
assert torch.__version__.split('+')[0] == os.environ['ATP_TORCH_VERSION']
assert torchvision.__version__.split('+')[0] == os.environ['ATP_TORCHVISION_VERSION']
assert torch.cuda.is_available(), 'Jetson CUDA is unavailable; CPU fallback is forbidden'
x=torch.ones((32,32),device='cuda');assert (x@x).mean().item()==32
boxes=torch.tensor([[0,0,10,10],[1,1,11,11]],device='cuda',dtype=torch.float32)
assert torchvision.ops.nms(boxes,torch.tensor([.9,.8],device='cuda'),.5).tolist()==[0]
print(torch.__version__,torchvision.__version__,torch.cuda.get_device_name(0))
proof = dict(architecture=platform.machine(), torch=torch.__version__, torchvision=torchvision.__version__,
             ultralytics=ultralytics.__version__, cuda=torch.version.cuda, gpu=torch.cuda.get_device_name(0),
             installation=os.environ['ATP_VISION_INSTALL_MODE'], cuda_matmul=True, cuda_nms=True)
(Path(os.environ['ATP_BUNDLE_ROOT'])/'var/wheels/vision-gpu-check.json').write_text(json.dumps(proof,indent=2))
PY
"$py" -m pip freeze > "$root/var/wheels/vision.lock.txt"
sha256sum "$root"/var/wheels/*.whl > "$root/var/wheels/SHA256SUMS"
