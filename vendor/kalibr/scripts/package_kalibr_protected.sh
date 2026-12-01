#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL_DIR="${ROOT_DIR}/install"
PACKAGE_NAME="${PACKAGE_NAME:-kalibr-protected}"
VERSION="${VERSION:-0.1.7}"
DEFAULT_PREFIX="${DEFAULT_PREFIX:-/opt/kalibr-protected}"
OUT_DIR="${OUT_DIR:-${ROOT_DIR}/dist}"
STAMP="$(date +%Y%m%d%H%M%S)"
ARCH="$(dpkg --print-architecture 2>/dev/null || uname -m)"
BUILD_ROOT="${OUT_DIR}/package-work-${STAMP}"
APP_ROOT="${BUILD_ROOT}/app"
DEB_ROOT="${BUILD_ROOT}/deb"
PAYLOAD="${BUILD_ROOT}/${PACKAGE_NAME}-payload.tar.gz"
RUN_FILE="${OUT_DIR}/${PACKAGE_NAME}_${VERSION}_${ARCH}_${STAMP}.run"
DEB_FILE="${OUT_DIR}/${PACKAGE_NAME}_${VERSION}_${ARCH}_${STAMP}.deb"

if [[ ! -d "${INSTALL_DIR}" ]]; then
  echo "error: install tree not found: ${INSTALL_DIR}" >&2
  exit 1
fi

mkdir -p "${OUT_DIR}" "${APP_ROOT}" "${DEB_ROOT}"

echo "[1/6] Copying install tree"
mkdir -p "${APP_ROOT}"
cp -a "${INSTALL_DIR}" "${APP_ROOT}/install"

for extra in calib_config README.md LICENSE TEACHING_KIT.md requirements-teaching.txt; do
  if [[ -e "${ROOT_DIR}/${extra}" ]]; then
    cp -a "${ROOT_DIR}/${extra}" "${APP_ROOT}/"
  fi
done

echo "[2/6] Compiling Python files and removing sources from staging"
python3 - "${APP_ROOT}/install" <<'PY'
from pathlib import Path
import os
import py_compile
import re
import stat
import sys

root = Path(sys.argv[1])

def compile_file(src: Path, dst: Path) -> None:
    relative_path = src.relative_to(root).as_posix()
    installed_path = f"/opt/kalibr-protected/install/{relative_path}"
    py_compile.compile(str(src), cfile=str(dst), dfile=installed_path, doraise=True)

py_files = sorted(root.rglob("*.py"))
for src in py_files:
    compile_file(src, src.with_suffix(".pyc"))

launcher_dirs = [root / "kalibr" / "bin", root / "kalibr" / "lib" / "kalibr"]
for launcher_dir in launcher_dirs:
    if not launcher_dir.is_dir():
        continue
    for src in sorted(p for p in launcher_dir.iterdir() if p.is_file() and not p.name.endswith(".pyc")):
        try:
            first_line = src.open("rb").readline(200)
        except OSError:
            continue
        if not (first_line.startswith(b"#!") and b"python" in first_line):
            continue
        dst = src.with_name(src.name + ".pyc")
        compile_file(src, dst)
        wrapper = f"""#!/usr/bin/env bash
set -e
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
exec python3 "${{SCRIPT_DIR}}/{src.name}.pyc" "$@"
"""
        src.write_text(wrapper, encoding="utf-8")
        src.chmod(src.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

setup_files = sorted(set(root.glob("*setup*")) | set(root.glob("local_setup.*")))
for setup_file in setup_files:
    if setup_file.is_file():
        try:
            text = setup_file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        text = re.sub(r"(_local_setup_util_sh\.py)(?!c)", r"\1c", text)
        text = re.sub(r"(_local_setup_util_ps1\.py)(?!c)", r"\1c", text)
        setup_file.write_text(text, encoding="utf-8")

for src in py_files:
    if src.exists():
        src.unlink()

remaining = [str(p) for p in root.rglob("*.py")]
if remaining:
    raise SystemExit("Python sources remain in staging:\n" + "\n".join(remaining[:50]))
PY

echo "[3/6] Creating relocatable launchers"
mkdir -p "${APP_ROOT}/bin"
for cmd_path in "${APP_ROOT}/install/kalibr/bin/"*; do
  [[ -f "${cmd_path}" && -x "${cmd_path}" ]] || continue
  cmd="$(basename "${cmd_path}")"
  cat > "${APP_ROOT}/bin/${cmd}" <<EOF
#!/usr/bin/env bash
set -eo pipefail
LAUNCHER_PATH="\$(readlink -f "\${BASH_SOURCE[0]}")"
ROOT_DIR="\$(CDPATH= cd -- "\$(dirname -- "\${LAUNCHER_PATH}")/.." && pwd)"
set +u
if [[ -f /opt/ros/humble/setup.bash ]]; then
  source /opt/ros/humble/setup.bash
fi
source "\${ROOT_DIR}/install/setup.bash"
set +u
export MPLBACKEND=Agg
unset QT_PLUGIN_PATH
unset QT_QPA_PLATFORM_PLUGIN_PATH
export QT_QPA_PLATFORM="\${QT_QPA_PLATFORM:-xcb}"
export QT_OPENGL="\${QT_OPENGL:-software}"
export LIBGL_ALWAYS_SOFTWARE="\${LIBGL_ALWAYS_SOFTWARE:-1}"
export __GLX_VENDOR_LIBRARY_NAME="\${__GLX_VENDOR_LIBRARY_NAME:-mesa}"
export MESA_LOADER_DRIVER_OVERRIDE="\${MESA_LOADER_DRIVER_OVERRIDE:-llvmpipe}"
export MESA_GL_VERSION_OVERRIDE="\${MESA_GL_VERSION_OVERRIDE:-3.3}"
exec "\${ROOT_DIR}/install/kalibr/bin/${cmd}" "\$@"
EOF
  chmod 0755 "${APP_ROOT}/bin/${cmd}"
done

cat > "${APP_ROOT}/bin/kalibr_teaching_ui_cpp" <<'EOF'
#!/usr/bin/env bash
set -eo pipefail
LAUNCHER_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "${LAUNCHER_PATH}")/.." && pwd)"
set +u
if [[ -f /opt/ros/humble/setup.bash ]]; then
  source /opt/ros/humble/setup.bash
fi
source "${ROOT_DIR}/install/setup.bash"
set +u
export MPLBACKEND=Agg
unset QT_PLUGIN_PATH
unset QT_QPA_PLATFORM_PLUGIN_PATH
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"
export QT_OPENGL="${QT_OPENGL:-software}"
export LIBGL_ALWAYS_SOFTWARE="${LIBGL_ALWAYS_SOFTWARE:-1}"
export __GLX_VENDOR_LIBRARY_NAME="${__GLX_VENDOR_LIBRARY_NAME:-mesa}"
export MESA_LOADER_DRIVER_OVERRIDE="${MESA_LOADER_DRIVER_OVERRIDE:-llvmpipe}"
export MESA_GL_VERSION_OVERRIDE="${MESA_GL_VERSION_OVERRIDE:-3.3}"
exec "${ROOT_DIR}/install/kalibr_teaching_cpp/lib/kalibr_teaching_cpp/kalibr_teaching_ui_cpp" "$@"
EOF
chmod 0755 "${APP_ROOT}/bin/kalibr_teaching_ui_cpp"

cat > "${APP_ROOT}/README.install" <<EOF
${PACKAGE_NAME} ${VERSION}

Installed layout:
  ${DEFAULT_PREFIX}/install      protected colcon install tree
  ${DEFAULT_PREFIX}/bin          launchers
  ${DEFAULT_PREFIX}/calib_config example calibration configs

Runtime requirements are intentionally not bundled:
  Ubuntu/ROS environment compatible with the build host
  ROS 2 Humble in /opt/ros/humble
  python3 matching the build ABI, currently $(python3 --version 2>&1)

Python source files are not included in this package. Python modules and entry
commands are delivered as CPython bytecode (*.pyc) plus shell launchers.
EOF

if find "${APP_ROOT}" -type f -name '*.py' | grep -q .; then
  echo "error: Python source files remain in app payload" >&2
  find "${APP_ROOT}" -type f -name '*.py' >&2
  exit 1
fi

echo "[4/6] Building .deb"
mkdir -p "${DEB_ROOT}/opt" "${DEB_ROOT}/usr/bin" "${DEB_ROOT}/DEBIAN"
cp -a "${APP_ROOT}" "${DEB_ROOT}/opt/kalibr-protected"
for launcher in "${DEB_ROOT}/opt/kalibr-protected/bin/"*; do
  ln -s "/opt/kalibr-protected/bin/$(basename "${launcher}")" "${DEB_ROOT}/usr/bin/$(basename "${launcher}")"
done
installed_size="$(du -sk "${DEB_ROOT}" | awk '{print $1}')"
cat > "${DEB_ROOT}/DEBIAN/control" <<EOF
Package: ${PACKAGE_NAME}
Version: ${VERSION}
Section: science
Priority: optional
Architecture: ${ARCH}
Maintainer: local <local@localhost>
Installed-Size: ${installed_size}
Depends: python3 (>= 3.10), python3 (<< 3.11), libpython3.10, libopenblas0,
 libboost-filesystem1.74.0, libboost-python1.74.0, libboost-regex1.74.0-icu70,
 libboost-serialization1.74.0, libboost-thread1.74.0, libcholmod3, libspqr2,
 libopencv-calib3d4.5d, libopencv-core4.5d, libopencv-features2d4.5d,
 libopencv-highgui4.5d, libopencv-imgcodecs4.5d, libopencv-imgproc4.5d,
 libqt5core5a, libqt5gui5, libqt5widgets5, libgl1-mesa-dri, libglx-mesa0,
 libegl1-mesa, mesa-utils, python3-igraph,
 python3-matplotlib, python3-numpy, python3-opencv, python3-scipy, python3-yaml,
 ros-humble-cv-bridge, ros-humble-rclcpp, ros-humble-rclpy,
 ros-humble-rosbag2-cpp, ros-humble-rosbag2-py, ros-humble-rosidl-runtime-py,
 ros-humble-sensor-msgs
Recommends: ros-humble-ros-base
Description: Protected Kalibr install tree
 Kalibr runtime package built from the local install tree. Python source files
 are not shipped; Python modules and entry commands are delivered as CPython
 bytecode plus shell launchers.
EOF
dpkg-deb --build --root-owner-group "${DEB_ROOT}" "${DEB_FILE}" >/dev/null

echo "[5/6] Building .run"
tar -czf "${PAYLOAD}" -C "${APP_ROOT}" .
cat > "${RUN_FILE}" <<'RUN_HEADER'
#!/usr/bin/env bash
set -euo pipefail

PREFIX="/opt/kalibr-protected"
CREATE_SYMLINKS=1

usage() {
  cat <<'EOF'
Usage:
  ./kalibr-protected.run [--prefix DIR] [--no-symlinks]

Defaults:
  --prefix /opt/kalibr-protected

The installer extracts a protected Kalibr runtime tree. Python source files are
not included; Python modules are shipped as CPython bytecode (*.pyc).
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --prefix)
      PREFIX="$2"
      shift 2
      ;;
    --no-symlinks)
      CREATE_SYMLINKS=0
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

ARCHIVE_LINE="$(awk '/^__KALIBR_PAYLOAD_BELOW__$/ { print NR + 1; exit 0; }' "$0")"
if [[ -z "${ARCHIVE_LINE}" ]]; then
  echo "error: embedded payload marker not found" >&2
  exit 1
fi

mkdir -p "${PREFIX}"
tail -n +"${ARCHIVE_LINE}" "$0" | tar -xz -C "${PREFIX}"

if [[ "${CREATE_SYMLINKS}" -eq 1 ]]; then
  if mkdir -p /usr/local/bin 2>/dev/null; then
    for launcher in "${PREFIX}/bin/"*; do
      ln -sf "${launcher}" "/usr/local/bin/$(basename "${launcher}")" 2>/dev/null || true
    done
  else
    echo "warning: cannot create /usr/local/bin; rerun with sudo or use --no-symlinks" >&2
  fi
fi

cat <<EOF
Installed to: ${PREFIX}

Run commands from:
  ${PREFIX}/bin

If symlinks were created, commands are also available from /usr/local/bin.
Example:
  kalibr_teaching_ui
  kalibr_teaching_ui_cpp
EOF
exit 0

__KALIBR_PAYLOAD_BELOW__
RUN_HEADER
cat "${PAYLOAD}" >> "${RUN_FILE}"
chmod 0755 "${RUN_FILE}"

echo "[6/6] Verifying package contents"
if dpkg-deb -c "${DEB_FILE}" | awk '{print $6}' | grep -E '\.py$' >/dev/null; then
  echo "error: .deb still contains Python source files" >&2
  dpkg-deb -c "${DEB_FILE}" | awk '{print $6}' | grep -E '\.py$' >&2
  exit 1
fi

ln -sfn "$(basename "${DEB_FILE}")" "${OUT_DIR}/${PACKAGE_NAME}_latest_${ARCH}.deb"
ln -sfn "$(basename "${RUN_FILE}")" "${OUT_DIR}/${PACKAGE_NAME}_latest_${ARCH}.run"

echo
echo "Built:"
echo "  ${DEB_FILE}"
echo "  ${RUN_FILE}"
echo
echo "No .py files are present in the generated .deb payload."
