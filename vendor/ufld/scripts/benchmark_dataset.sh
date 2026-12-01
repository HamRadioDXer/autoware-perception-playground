#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
native_build_dir="${UFLDV2_NATIVE_BUILD_DIR:-${project_dir}/native_build}"
demo="${native_build_dir}/ufldv2_demo"
fp16_engine="${UFLDV2_FP16_ENGINE:-${project_dir}/models/culane_res18_fp16_optimized.engine}"
int8_engine="${UFLDV2_INT8_ENGINE:-${project_dir}/models/culane_res18_int8.engine}"
result_dir="${project_dir}/outputs/benchmark"
warmup_frames="${UFLDV2_WARMUP_FRAMES:-20}"

for required in "${demo}" "${fp16_engine}" "${int8_engine}"; do
  if [[ ! -e "${required}" ]]; then
    echo "Missing required file: ${required}" >&2
    exit 1
  fi
done

bash "${project_dir}/scripts/download_test_data.sh"
mkdir -p "${result_dir}"

videos=(solidWhiteRight solidYellowLeft challenge)
for video in "${videos[@]}"; do
  input="${project_dir}/data/udacity/${video}.mp4"
  echo "Benchmarking FP16: ${video}"
  "${demo}" --engine "${fp16_engine}" --input "${input}" \
    --json "${result_dir}/${video}_fp16.json" \
    --warmup-frames "${warmup_frames}" \
    | tee "${result_dir}/${video}_fp16.log"

  echo "Benchmarking INT8: ${video}"
  "${demo}" --engine "${int8_engine}" --input "${input}" \
    --json "${result_dir}/${video}_int8.json" \
    --warmup-frames "${warmup_frames}" \
    | tee "${result_dir}/${video}_int8.log"

  python3 "${project_dir}/scripts/compare_detections.py" \
    "${result_dir}/${video}_fp16.json" \
    "${result_dir}/${video}_int8.json" \
    --warmup-frames "${warmup_frames}" \
    --output "${result_dir}/${video}_comparison.json"
done

echo "Benchmark reports: ${result_dir}"
