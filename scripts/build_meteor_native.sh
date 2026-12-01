#!/usr/bin/env bash
set -euo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
build_dir="${METEOR_TEACHING_BUILD_DIR:-$platform_dir/var/meteor/build}"
install_dir="${METEOR_TEACHING_INSTALL_DIR:-$platform_dir/var/meteor}"
cmake -S "$platform_dir/vendor/meteor/deploy/dla_cpp" -B "$build_dir" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$install_dir"
cmake --build "$build_dir" --target meteor_teaching -j"${METEOR_BUILD_JOBS:-2}"
install -d "$install_dir/bin"
install -m 0755 "$build_dir/meteor_teaching" "$install_dir/bin/meteor_teaching"
# Build libraries into a separate candidate directory. Deployers validate their
# engine/plugin numerical compatibility before making these the pinned runtime.
plugin_build="$build_dir/lift_plugin"
cmake -S "$platform_dir/vendor/meteor/deploy/cpp/liftbench/plugin" -B "$plugin_build" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=87 \
  -DCMAKE_CUDA_COMPILER="${CUDACXX:-/usr/local/cuda/bin/nvcc}"
cmake --build "$plugin_build" --target meteor_lift -j"${METEOR_BUILD_JOBS:-2}"
install -d "$install_dir/lib-candidate"
install -m 0755 "$plugin_build/libmeteor_lift.so" "$install_dir/lib-candidate/libmeteor_lift.so"
"${CUDACXX:-/usr/local/cuda/bin/nvcc}" -O3 -arch=sm_87 --shared -Xcompiler -fPIC \
  "$platform_dir/vendor/meteor/deploy/dla_cpp/cuda/dla_normalize.cu" \
  -o "$install_dir/lib-candidate/libdla_normalize.so"
