#!/usr/bin/env bash
set -eo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ros_install_dir="${UFLDV2_ROS_INSTALL_DIR:-${project_dir}/ros2_install}"
source /opt/ros/humble/setup.bash
source "${ros_install_dir}/setup.bash"
set -u

export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-87}"
export ROS_LOG_DIR=/tmp/ufldv2-ros-log
mkdir -p "${ROS_LOG_DIR}" "${project_dir}/outputs"
node_log=/tmp/ufldv2_ros2_node.log
publisher_log=/tmp/ufldv2_ros2_publisher.log
lane_output="${project_dir}/outputs/ros2_lane_sample.yaml"

ros2 launch ufldv2_ros2 ufldv2.launch.py \
  input_topic:=/ufldv2/test/image \
  lanes_topic:=/ufldv2/test/lanes \
  publish_overlay:=false >"${node_log}" 2>&1 &
node_pid=$!

python3 "${project_dir}/scripts/ros2_image_publisher.py" --ros-args \
  -p image_path:="${project_dir}/third_party/Ultra-Fast-Lane-Detection-v2/example.mp4" \
  -p frame_index:=50 \
  -p topic:=/ufldv2/test/image \
  -p rate_hz:=5.0 >"${publisher_log}" 2>&1 &
publisher_pid=$!

cleanup() {
  kill "${node_pid}" "${publisher_pid}" 2>/dev/null || true
  wait "${node_pid}" "${publisher_pid}" 2>/dev/null || true
}
trap cleanup EXIT

# Let TensorRT finish lazy initialization and CUDA Graph capture before the
# sample is collected, so the reported timing represents steady state.
sleep 2
timeout 30 ros2 topic echo --once /ufldv2/test/lanes \
  ufldv2_ros2/msg/LaneArray --qos-profile sensor_data >"${lane_output}"
ros2 topic info /ufldv2/test/lanes -v
sed -n '1,12p' "${node_log}"
sed -n '1,40p' "${lane_output}"
