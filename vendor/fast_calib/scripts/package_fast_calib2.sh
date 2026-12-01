#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="${ROOT_DIR}/dist"
WORK_DIR="${DIST_DIR}/package-work"
ROS_SETUP="/opt/ros/humble/setup.bash"
SKIP_BUILD=0

if [ "${1:-}" = "--skip-build" ]; then
  SKIP_BUILD=1
elif [ "${1:-}" != "" ]; then
  echo "Usage: $0 [--skip-build]" >&2
  exit 2
fi

if [ ! -f "${ROS_SETUP}" ]; then
  echo "ROS2 Humble not found: ${ROS_SETUP}" >&2
  exit 1
fi

source_setup() {
  set +u
  # shellcheck disable=SC1090
  source "$1"
  set -u
}

source_setup "${ROS_SETUP}"
export CCACHE_TEMPDIR="${TMPDIR:-/tmp}/fast-calib2-ccache"
export CCACHE_DIR="${TMPDIR:-/tmp}/fast-calib2-ccache-cache"
mkdir -p "${CCACHE_TEMPDIR}" "${CCACHE_DIR}"

if ! ros2 pkg prefix livox_ros_driver2 >/dev/null 2>&1; then
  echo "livox_ros_driver2 is not available in the current ROS environment." >&2
  echo "Source its install/setup.bash before running this script." >&2
  exit 1
fi
LIVOX_PREFIX="$(ros2 pkg prefix livox_ros_driver2)"
LIVOX_SDK_LIB="$(ldconfig -p | awk '/liblivox_lidar_sdk_shared[.]so/{print $NF; exit}')"
if [ -z "${LIVOX_SDK_LIB}" ] || [ ! -f "${LIVOX_SDK_LIB}" ]; then
  echo "Livox SDK runtime library not found: liblivox_lidar_sdk_shared.so" >&2
  exit 1
fi

if [ "${SKIP_BUILD}" -eq 0 ]; then
  cd "${ROOT_DIR}"
  colcon build --packages-select fast_calib --cmake-clean-cache \
    --cmake-args -DCMAKE_BUILD_TYPE=Release
fi

FAST_PREFIX="${ROOT_DIR}/install/fast_calib"
GUI_ENTRY="${FAST_PREFIX}/lib/fast_calib/fast_calib_gui.py"
if [ ! -x "${FAST_PREFIX}/lib/fast_calib/fast_calib" ] || [ ! -f "${GUI_ENTRY}" ] \
    || [ ! -f "${FAST_PREFIX}/lib/fast_calib/ui_theme.py" ] \
    || [ ! -f "${FAST_PREFIX}/lib/fast_calib/ui_assets/check.svg" ] \
    || [ ! -f "${FAST_PREFIX}/lib/fast_calib/ui_assets/chevron-up.svg" ] \
    || [ ! -f "${FAST_PREFIX}/lib/fast_calib/ui_assets/chevron-down.svg" ]; then
  echo "Built fast_calib install tree is incomplete: ${FAST_PREFIX}" >&2
  exit 1
fi

VERSION="$(sed -n 's:.*<version>\([^<]*\)</version>.*:\1:p' "${ROOT_DIR}/package.xml" | head -1)"
ARCH="$(dpkg --print-architecture)"
STAMP="$(date +%Y%m%d%H%M%S)"
BASE="fast-calib2_${VERSION}_${ARCH}_${STAMP}"

rm -rf "${WORK_DIR}"
mkdir -p "${WORK_DIR}/app/fast-calib2" "${WORK_DIR}/deb/DEBIAN" "${DIST_DIR}"

APP="${WORK_DIR}/app/fast-calib2"
cp -a "${FAST_PREFIX}" "${APP}/fast_calib"
cp -a "${LIVOX_PREFIX}" "${APP}/livox_ros_driver2"
install -Dm755 "${LIVOX_SDK_LIB}" \
  "${APP}/livox_ros_driver2/lib/liblivox_lidar_sdk_shared.so"

# Runtime launch is handled by our relocatable launcher. Remove generated
# development/setup files that embed the build machine's workspace prefix.
for package in fast_calib livox_ros_driver2; do
  rm -rf "${APP}/${package}/include"
  rm -rf "${APP}/${package}/share/${package}/cmake"
  rm -rf "${APP}/${package}/share/${package}/environment"
  rm -rf "${APP}/${package}/share/${package}/hook"
  rm -f "${APP}/${package}/share/${package}"/local_setup.*
  rm -f "${APP}/${package}/share/${package}"/package.*
  rm -rf "${APP}/${package}/share/ament_index/resource_index/parent_prefix_path"
done
find "${APP}" -type d -name __pycache__ -prune -exec rm -rf {} +

install -Dm755 "${ROOT_DIR}/packaging/fast-calib2-launcher" "${APP}/bin/fast-calib2"
install -Dm644 "${ROOT_DIR}/packaging/fast-calib2.desktop" "${APP}/share/applications/fast-calib2.desktop"
install -Dm644 "${ROOT_DIR}/README.md" "${APP}/share/doc/README.md"
install -Dm644 "${ROOT_DIR}/PACKAGING.md" "${APP}/share/doc/PACKAGING.md"
install -Dm644 "${ROOT_DIR}/LICENSE" "${APP}/share/doc/LICENSE"
install -Dm644 "${ROOT_DIR}/docs/UI改版说明.md" "${APP}/share/doc/docs/UI改版说明.md"
cp -a "${ROOT_DIR}/docs/ui" "${APP}/share/doc/docs/ui"

DEB_ROOT="${WORK_DIR}/deb"
mkdir -p "${DEB_ROOT}/opt" "${DEB_ROOT}/usr/bin" "${DEB_ROOT}/usr/share/applications" \
  "${DEB_ROOT}/usr/share/doc/fast-calib2"
cp -a "${APP}" "${DEB_ROOT}/opt/fast-calib2"
ln -s /opt/fast-calib2/bin/fast-calib2 "${DEB_ROOT}/usr/bin/fast-calib2"
cp "${ROOT_DIR}/packaging/fast-calib2.desktop" "${DEB_ROOT}/usr/share/applications/fast-calib2.desktop"
cp "${ROOT_DIR}/README.md" "${ROOT_DIR}/PACKAGING.md" "${ROOT_DIR}/LICENSE" \
  "${DEB_ROOT}/usr/share/doc/fast-calib2/"
cp -a "${APP}/share/doc/docs" "${DEB_ROOT}/usr/share/doc/fast-calib2/docs"

cat > "${DEB_ROOT}/DEBIAN/control" <<EOF
Package: fast-calib2
Version: ${VERSION}
Section: science
Priority: optional
Architecture: ${ARCH}
Maintainer: FAST-Calib2 Maintainers
Depends: bash, python3 (>= 3.10), python3-pyqt5, libqt5svg5, python3-yaml, python3-numpy, python3-scipy, python3-opencv, python3-open3d, libpcl-dev, libopencv-dev, ros-humble-ros-base, ros-humble-rclcpp, ros-humble-sensor-msgs, ros-humble-geometry-msgs, ros-humble-pcl-ros, ros-humble-pcl-conversions, ros-humble-rosbag2-cpp, ros-humble-rosbag2-storage, ros-humble-rosbag2-py, ros-humble-ament-index-cpp, ros-humble-cv-bridge, ros-humble-image-transport
Description: FAST-Calib2 LiDAR-camera calibration GUI
 Commercial calibration and inspection GUI for LiDAR-camera extrinsics.
 The package includes the FAST-Calib2 binaries and Livox message runtime.
EOF

DEB_PATH="${DIST_DIR}/${BASE}.deb"
dpkg-deb --build --root-owner-group "${DEB_ROOT}" "${DEB_PATH}"

PAYLOAD="${WORK_DIR}/payload.tar.gz"
tar -czf "${PAYLOAD}" -C "${WORK_DIR}/app" fast-calib2
RUN_PATH="${DIST_DIR}/${BASE}.run"
cp "${ROOT_DIR}/packaging/run-installer-header.sh" "${RUN_PATH}"
cat "${PAYLOAD}" >> "${RUN_PATH}"
chmod 755 "${RUN_PATH}"

ln -sfn "$(basename "${DEB_PATH}")" "${DIST_DIR}/fast-calib2_latest_${ARCH}.deb"
ln -sfn "$(basename "${RUN_PATH}")" "${DIST_DIR}/fast-calib2_latest_${ARCH}.run"

echo "Verifying package payloads..."
dpkg-deb -c "${DEB_PATH}" > "${WORK_DIR}/deb-manifest.txt"
grep -q 'opt/fast-calib2/bin/fast-calib2' "${WORK_DIR}/deb-manifest.txt"
"${RUN_PATH}" --help >/dev/null

echo "Created:"
echo "  ${DEB_PATH}"
echo "  ${RUN_PATH}"
