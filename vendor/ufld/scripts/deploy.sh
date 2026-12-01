#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
native_build_dir="${UFLDV2_NATIVE_BUILD_DIR:-${project_dir}/native_build}"
export CCACHE_DIR="${project_dir}/.ccache"
export CCACHE_TEMPDIR="/tmp/ufldv2-ccache-tmp"
mkdir -p "${CCACHE_DIR}" "${CCACHE_TEMPDIR}"
venv_dir="${project_dir}/.venv-export"
checkpoint="${project_dir}/models/culane_res18.pth"
onnx_model="${project_dir}/models/culane_res18.onnx"
precision="${UFLDV2_PRECISION:-fp16}"
default_calibration_data="${project_dir}/data/udacity/solidYellowLeft.mp4"
calibration_data="${UFLDV2_CALIBRATION_DATA:-${default_calibration_data}}"
case "${precision}" in
  fp16)
    engine="${project_dir}/models/culane_res18_fp16_optimized.engine"
    precision_arguments=(--fp16)
    ;;
  int8)
    engine="${project_dir}/models/culane_res18_int8.engine"
    precision_arguments=(
      --int8
      --calibration-data "${calibration_data}"
      --calibration-cache "${UFLDV2_CALIBRATION_CACHE:-${project_dir}/models/culane_res18_int8.cache}"
      --calibration-samples "${UFLDV2_CALIBRATION_SAMPLES:-200}"
      --calibration-stride "${UFLDV2_CALIBRATION_STRIDE:-3}"
    )
    ;;
  *)
    echo "UFLDV2_PRECISION must be fp16 or int8, got: ${precision}" >&2
    exit 1
    ;;
esac
model_url="https://drive.usercontent.google.com/download?id=1oEjJraFr-3lxhX_OXduAGFWalWa6Xh3W&export=download&confirm=t"
expected_size=825264756
expected_sha256=956616371ee758551c455d28c1c8a9732b39d7fbd85bc70b9869424a5121f967
upstream_dir="${project_dir}/third_party/Ultra-Fast-Lane-Detection-v2"

if [[ ! -f "${upstream_dir}/model/model_culane.py" ]]; then
  mkdir -p "${project_dir}/third_party"
  git clone --depth 1 https://github.com/cfzd/Ultra-Fast-Lane-Detection-v2.git \
    "${upstream_dir}"
fi

mkdir -p "${project_dir}/models"
if [[ ! -f "${checkpoint}" ]] || [[ "$(stat -c '%s' "${checkpoint}")" -ne "${expected_size}" ]]; then
  curl -fL --retry 3 --retry-delay 2 --continue-at - \
    "${model_url}" --output "${checkpoint}"
fi
if ! echo "${expected_sha256}  ${checkpoint}" | sha256sum --check --status; then
  echo "Checkpoint checksum mismatch: ${checkpoint}" >&2
  exit 1
fi

if [[ ! -x "${venv_dir}/bin/python" ]]; then
  python3 -m venv "${venv_dir}"
fi
export PIP_CONFIG_FILE=/dev/null
if command -v uv >/dev/null 2>&1; then
  UV_CACHE_DIR="${project_dir}/.uv-cache" uv pip install \
    --python "${venv_dir}/bin/python" \
    --index-url https://mirrors.aliyun.com/pypi/simple \
    'numpy==1.26.4' 'filelock==3.13.1' 'typing-extensions==4.12.2' \
    'sympy==1.12' 'networkx==3.2.1' 'jinja2==3.1.4' \
    'fsspec==2024.2.0' 'pillow==10.2.0' 'protobuf==4.25.3' \
    'requests==2.31.0' 'markupsafe==2.1.5' 'mpmath==1.3.0'
  UV_CACHE_DIR="${project_dir}/.uv-cache" uv pip install \
    --python "${venv_dir}/bin/python" --no-deps \
    --index-url https://download.pytorch.org/whl/cpu \
    'torch==2.2.2+cpu' 'torchvision==0.17.2+cpu'
  UV_CACHE_DIR="${project_dir}/.uv-cache" uv pip install \
    --python "${venv_dir}/bin/python" --no-deps \
    --index-url https://mirrors.aliyun.com/pypi/simple 'onnx==1.16.2'
else
  "${venv_dir}/bin/pip" install \
    --index-url https://mirrors.aliyun.com/pypi/simple \
    'numpy==1.26.4' 'filelock==3.13.1' 'typing-extensions==4.12.2' \
    'sympy==1.12' 'networkx==3.2.1' 'jinja2==3.1.4' \
    'fsspec==2024.2.0' 'pillow==10.2.0' 'protobuf==4.25.3' \
    'requests==2.31.0' 'markupsafe==2.1.5' 'mpmath==1.3.0'
  "${venv_dir}/bin/pip" install --no-deps \
    --index-url https://download.pytorch.org/whl/cpu \
    'torch==2.2.2+cpu' 'torchvision==0.17.2+cpu'
  "${venv_dir}/bin/pip" install --no-deps \
    --index-url https://mirrors.aliyun.com/pypi/simple 'onnx==1.16.2'
fi

if [[ ! -f "${onnx_model}" ]]; then
  "${venv_dir}/bin/python" "${project_dir}/scripts/export_onnx.py" \
    --checkpoint "${checkpoint}" \
    --output "${onnx_model}" \
    --upstream "${upstream_dir}"
fi

cmake_arguments=(-DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON)
if [[ -n "${UFLDV2_CUDA_ARCH:-}" ]]; then
  cmake_arguments+=("-DCMAKE_CUDA_ARCHITECTURES=${UFLDV2_CUDA_ARCH}")
fi
cmake -S "${project_dir}" -B "${native_build_dir}" \
  "${cmake_arguments[@]}"
cmake --build "${native_build_dir}" --parallel
ctest --test-dir "${native_build_dir}" --output-on-failure

if [[ "${precision}" == "int8" &&
      "${calibration_data}" == "${default_calibration_data}" ]]; then
  bash "${project_dir}/scripts/download_test_data.sh"
fi

if [[ ! -f "${engine}" ]] || [[ "${UFLDV2_FORCE_REBUILD:-0}" == "1" ]]; then
  builder_arguments=(
    --onnx "${onnx_model}"
    --engine "${engine}"
    --workspace-mib "${UFLDV2_WORKSPACE_MIB:-512}"
    --builder-optimization-level "${UFLDV2_BUILDER_OPTIMIZATION_LEVEL:-0}"
    --max-threads 2
    --max-aux-streams 0
    "${precision_arguments[@]}"
  )
  if [[ -n "${UFLDV2_DLA_CORE:-}" ]]; then
    builder_arguments+=(--dla-core "${UFLDV2_DLA_CORE}")
  fi
  "${native_build_dir}/ufldv2_build_engine" \
    "${builder_arguments[@]}"
fi

bash "${project_dir}/scripts/build_ros2.sh"

echo "Deployment ready (${precision}): ${engine}"
