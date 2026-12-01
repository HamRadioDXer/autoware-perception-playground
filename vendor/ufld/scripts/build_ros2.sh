#!/usr/bin/env bash
set -eo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ros_build_dir="${UFLDV2_ROS_BUILD_DIR:-${project_dir}/ros2_build}"
ros_install_dir="${UFLDV2_ROS_INSTALL_DIR:-${project_dir}/ros2_install}"
ros_log_dir="${UFLDV2_ROS_LOG_DIR:-${project_dir}/ros2_log}"
export CCACHE_DIR="${project_dir}/.ccache"
export CCACHE_TEMPDIR="/tmp/ufldv2-ccache-tmp"
mkdir -p "${CCACHE_DIR}" "${CCACHE_TEMPDIR}"
source /opt/ros/humble/setup.bash
set -u

cmake_arguments=(-DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON)
if [[ -n "${UFLDV2_CUDA_ARCH:-}" ]]; then
  cmake_arguments+=("-DCMAKE_CUDA_ARCHITECTURES=${UFLDV2_CUDA_ARCH}")
fi

colcon --log-base "${ros_log_dir}" build \
  --base-paths "${project_dir}" \
  --build-base "${ros_build_dir}" \
  --install-base "${ros_install_dir}" \
  --symlink-install \
  --cmake-args "${cmake_arguments[@]}"

echo "source ${ros_install_dir}/setup.bash"
