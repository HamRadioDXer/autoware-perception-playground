#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
model_file="/proc/device-tree/model"
jetson_model="unknown Jetson"
if [[ -r "${model_file}" ]]; then
  jetson_model="$(tr -d '\0' < "${model_file}")"
fi

if [[ -z "${UFLDV2_CUDA_ARCH:-}" ]]; then
  case "${jetson_model}" in
    *Orin*) export UFLDV2_CUDA_ARCH=87 ;;
    *Xavier*) export UFLDV2_CUDA_ARCH=72 ;;
    *TX2*) export UFLDV2_CUDA_ARCH=62 ;;
    *Nano*|*TX1*) export UFLDV2_CUDA_ARCH=53 ;;
    *)
      echo "Cannot infer CUDA architecture from: ${jetson_model}" >&2
      echo "Set UFLDV2_CUDA_ARCH explicitly, e.g. 87 for Jetson Orin." >&2
      exit 1
      ;;
  esac
fi

# INT8 is the default for maximum throughput. Use UFLDV2_PRECISION=fp16 when
# the deployment's accuracy acceptance test prefers FP16.
export UFLDV2_PRECISION="${UFLDV2_PRECISION:-int8}"
export UFLDV2_FORCE_REBUILD="${UFLDV2_FORCE_REBUILD:-1}"
export UFLDV2_NATIVE_BUILD_DIR="${UFLDV2_NATIVE_BUILD_DIR:-${project_dir}/native_build_jetson}"
export UFLDV2_ROS_BUILD_DIR="${UFLDV2_ROS_BUILD_DIR:-${project_dir}/ros2_build_jetson}"
export UFLDV2_ROS_INSTALL_DIR="${UFLDV2_ROS_INSTALL_DIR:-${project_dir}/ros2_install_jetson}"
export UFLDV2_ROS_LOG_DIR="${UFLDV2_ROS_LOG_DIR:-${project_dir}/ros2_log_jetson}"
export UFLDV2_CALIBRATION_CACHE="${UFLDV2_CALIBRATION_CACHE:-${project_dir}/models/culane_res18_int8_jetson.cache}"

echo "Jetson model: ${jetson_model}"
echo "CUDA architecture: ${UFLDV2_CUDA_ARCH}"
echo "TensorRT precision: ${UFLDV2_PRECISION}"
bash "${project_dir}/scripts/deploy.sh"
