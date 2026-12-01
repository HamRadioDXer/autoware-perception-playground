#!/usr/bin/env bash
# Administrator-only fallback for Jetson kernels denying unprivileged namespaces.
# Uses the distribution's sandbox implementation, restricted to the app user's group.
set -euo pipefail
if [[ "$EUID" != 0 ]]; then
  exec sudo /bin/bash "$0" "$@"
fi
target_user="${1:-jetson}"
id "$target_user" >/dev/null
command -v systemd-run >/dev/null
command -v loginctl >/dev/null
test "$(stat -fc %T /sys/fs/cgroup)" = cgroup2fs
target_group="$(id -gn "$target_user")"
test "$(stat -c %u /usr/bin/bwrap)" = 0
test -x /usr/bin/bwrap
install -d -o root -g root -m 0755 /usr/local/libexec
install -o root -g "$target_group" -m 4750 /usr/bin/bwrap /usr/local/libexec/atp-meteor-bwrap
probe=(/usr/local/libexec/atp-meteor-bwrap --die-with-parent --new-session
  --unshare-pid --unshare-net --unshare-ipc --unshare-uts
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib
  --proc /proc --dev /dev /bin/true)
if ! runuser -u "$target_user" -- "${probe[@]}"; then
  chmod 0750 /usr/local/libexec/atp-meteor-bwrap
  echo 'Sandbox probe failed; elevated mode was removed. EXP10 remains disabled.' >&2
  exit 1
fi
# Keep per-job resource scopes available when no SSH or desktop session remains.
# This does not place limits on the API, worker, or other experiments.
loginctl enable-linger "$target_user"
echo "METEOR sandbox installed and namespace probe passed for $target_user."
echo "Per-user service persistence enabled; model jobs use separate bounded resource scopes."
echo 'No JetPack, driver, system bwrap, or global kernel settings were changed.'
