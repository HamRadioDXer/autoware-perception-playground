#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
target_dir="${project_dir}/data/udacity"
temporary_dir="$(mktemp -d /tmp/ufldv2-data.XXXXXX)"
trap 'rm -rf "${temporary_dir}"' EXIT

base_url="https://raw.githubusercontent.com/udacity/CarND-LaneLines-P1/master"
max_bytes=$((50 * 1024 * 1024))

files=(
  "solidWhiteRight.mp4|2641803|2d8e14b46fe89afbc8ad1f718685cf09b83e85a324095031c38186a9f0535417"
  "solidYellowLeft.mp4|8008635|75a63e3b2ae2fe04ec57beace9b680daa417a905d9e9656f445e510b1b70c17d"
  "challenge.mp4|15093678|e91ddd5dcae65c2570bb2ee72d9b268c296f6893bf3eb68e7976b843e0e53a47"
)

mkdir -p "${target_dir}"
total_bytes=0
for record in "${files[@]}"; do
  IFS='|' read -r filename expected_size expected_sha256 <<<"${record}"
  output="${target_dir}/${filename}"
  if [[ -f "${output}" ]] &&
     [[ "$(stat -c '%s' "${output}")" -eq "${expected_size}" ]] &&
     echo "${expected_sha256}  ${output}" | sha256sum --check --status; then
    echo "Verified existing ${filename}"
  else
    download="${temporary_dir}/${filename}"
    curl -fL --retry 3 --retry-delay 2 \
      "${base_url}/${filename}" --output "${download}"
    if [[ "$(stat -c '%s' "${download}")" -ne "${expected_size}" ]]; then
      echo "Unexpected size for ${filename}" >&2
      exit 1
    fi
    echo "${expected_sha256}  ${download}" | sha256sum --check --status
    mv "${download}" "${output}"
    echo "Downloaded and verified ${filename}"
  fi
  total_bytes=$((total_bytes + expected_size))
done

if ((total_bytes > max_bytes)); then
  echo "Test data exceeds the 50 MiB limit: ${total_bytes} bytes" >&2
  exit 1
fi

echo "Test data ready: ${total_bytes} bytes ($((total_bytes / 1024 / 1024)) MiB)"
echo "Source: https://github.com/udacity/CarND-LaneLines-P1 (MIT License)"
