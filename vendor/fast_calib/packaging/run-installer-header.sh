#!/usr/bin/env bash
set -euo pipefail

DEFAULT_PREFIX="/opt/fast-calib2"
PREFIX="${DEFAULT_PREFIX}"
CREATE_LINKS=1
INSTALL_DEPS=0

DEPS=(
  python3 python3-pyqt5 libqt5svg5 python3-yaml python3-numpy python3-scipy
  python3-opencv python3-open3d libpcl-dev libopencv-dev
  ros-humble-ros-base ros-humble-rclcpp ros-humble-sensor-msgs
  ros-humble-geometry-msgs ros-humble-pcl-ros ros-humble-pcl-conversions
  ros-humble-rosbag2-cpp ros-humble-rosbag2-storage ros-humble-rosbag2-py
  ros-humble-ament-index-cpp ros-humble-cv-bridge ros-humble-image-transport
)

usage() {
  cat <<'EOF'
FAST-Calib2 self-extracting installer

Usage:
  ./fast-calib2.run [--prefix PATH] [--no-symlinks] [--install-deps]

Options:
  --prefix PATH    Install under PATH (default: /opt/fast-calib2)
  --no-symlinks    Do not create /usr/local/bin or desktop entries
  --install-deps   Install Ubuntu/ROS dependencies with apt-get
  --help           Show this help
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="${2:?--prefix requires a path}"; shift 2 ;;
    --no-symlinks) CREATE_LINKS=0; shift ;;
    --install-deps) INSTALL_DEPS=1; shift ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ "${INSTALL_DEPS}" -eq 1 ]; then
  if [ "$(id -u)" -ne 0 ]; then
    echo "--install-deps requires root. Run with sudo." >&2
    exit 1
  fi
  apt-get update
  apt-get install -y "${DEPS[@]}"
fi

missing=()
for package in "${DEPS[@]}"; do
  dpkg-query -W -f='${Status}' "${package}" 2>/dev/null | grep -q "install ok installed" || missing+=("${package}")
done
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Missing runtime packages:" >&2
  printf '  %s\n' "${missing[@]}" >&2
  echo "Install them first, or rerun this installer with sudo --install-deps." >&2
  exit 1
fi

if [ "${PREFIX}" = "${DEFAULT_PREFIX}" ] && [ "$(id -u)" -ne 0 ]; then
  echo "Installing to ${DEFAULT_PREFIX} requires root. Run with sudo or use --prefix." >&2
  exit 1
fi

archive_line="$(awk '/^__FAST_CALIB2_ARCHIVE_BELOW__$/{print NR + 1; exit 0;}' "$0")"
if [ -z "${archive_line}" ]; then
  echo "Installer payload marker not found." >&2
  exit 1
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "${tmp_dir}"' EXIT
tail -n +"${archive_line}" "$0" | tar -xzf - -C "${tmp_dir}"

mkdir -p "${PREFIX}"
cp -a "${tmp_dir}/fast-calib2/." "${PREFIX}/"

if [ "${CREATE_LINKS}" -eq 1 ]; then
  if [ "$(id -u)" -ne 0 ]; then
    echo "Skipping system links because installer is not running as root."
  else
    ln -sfn "${PREFIX}/bin/fast-calib2" /usr/local/bin/fast-calib2
    install -Dm644 "${PREFIX}/share/applications/fast-calib2.desktop" \
      /usr/local/share/applications/fast-calib2.desktop
  fi
fi

echo "FAST-Calib2 installed to ${PREFIX}"
echo "Launch with: ${PREFIX}/bin/fast-calib2"
exit 0

__FAST_CALIB2_ARCHIVE_BELOW__
