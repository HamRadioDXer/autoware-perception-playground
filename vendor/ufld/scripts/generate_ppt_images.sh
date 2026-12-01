#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
demo="${UFLDV2_DEMO:-${project_dir}/native_build/ufldv2_demo}"
engine="${UFLDV2_ENGINE:-${project_dir}/models/culane_res18_int8.engine}"
data_dir="${project_dir}/data/udacity"
output_dir="${project_dir}/outputs/ppt"
source_dir="${output_dir}/source_frames"

if [[ ! -x "${demo}" ]]; then
  echo "Missing executable: ${demo}" >&2
  exit 1
fi
if [[ ! -f "${engine}" ]]; then
  echo "Missing TensorRT engine: ${engine}" >&2
  exit 1
fi

bash "${project_dir}/scripts/download_test_data.sh"
mkdir -p "${source_dir}"

samples=(
  "01_challenge_curve|challenge.mp4|1.0"
  "02_challenge_traffic|challenge.mp4|4.5"
  "03_challenge_shadow|challenge.mp4|8.5"
  "04_white_lane_straight|solidWhiteRight.mp4|1.2"
  "05_white_lane_traffic|solidWhiteRight.mp4|6.4"
  "06_yellow_lane_start|solidYellowLeft.mp4|2.0"
  "07_yellow_lane_curve|solidYellowLeft.mp4|13.0"
  "08_yellow_lane_far|solidYellowLeft.mp4|24.0"
)

for sample in "${samples[@]}"; do
  IFS='|' read -r name video timestamp <<<"${sample}"
  source_image="${source_dir}/${name}.png"
  output_image="${output_dir}/${name}_ufldv2_int8.png"
  ffmpeg -hide_banner -loglevel error -y -ss "${timestamp}" \
    -i "${data_dir}/${video}" -frames:v 1 "${source_image}"
  "${demo}" --engine "${engine}" --input "${source_image}" \
    --output "${output_image}"
  echo "Saved ${output_image}"
done

echo "Eight PPT images are ready in: ${output_dir}"
