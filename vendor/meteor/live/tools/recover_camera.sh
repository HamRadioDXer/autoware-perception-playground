#!/usr/bin/env bash
# One-shot maintenance helper for this Orin's sg_imx390 driver.
# Sensor rebind only: no MAX96712 unload, raw I2C writes or power-mode changes.
set -euo pipefail
export LC_ALL=C

usage() {
  cat <<'HELP'
Usage:
  recover_camera.sh --check 9-0044        inspect target; no driver writes
  sudo recover_camera.sh --apply 9-0044   rebind sensor, then validate 150 frames
  recover_camera.sh --analyze LOG        validate a saved verbose v4l2-ctl log

Use the physical I2C id, not a video number. 9-0044 is currently video3.
All camera clients must be stopped before --apply. Busy devices cause refusal.
The helper does not stop user processes or restart services automatically.
Passing the transport check does not prove that image colors are correct.
Sensor rebind does not reset MAX96712. It failed to recover 9-0044 on 2026-11-23.
HELP
}

analyze() {
  awk '
    /VIDIOC_[A-Z0-9_]+ returned -[0-9]+/ {
      ioctl_errors++;
      if (index($0,"VIDIOC_STREAMON")) streamon_failed=1;
    }
    /^cap dqbuf:/ {
      total++; ts=0; bytes=0; frame_seq=-1;
      for (i=1;i<=NF;i++) {
        if ($i=="ts:") ts=$(i+1)+0;
        if ($i=="bytesused:") bytes=$(i+1)+0;
        if ($i=="seq:") frame_seq=$(i+1)+0;
      }
      error=(index($0,"(error,")>0);
      if (error) errors++;
      if (ts<=0) invalid_ts++;
      if (bytes!=4147200) invalid_size++;
      if (!error && ts>0 && bytes==4147200) {
        if (valid && (ts<=last_ts || frame_seq<=last_seq)) nonmonotonic++;
        if (!valid) first_ts=ts;
        last_ts=ts; last_seq=frame_seq; valid++;
      }
    }
    END {
      fps=(valid>1 && last_ts>first_ts)?(valid-1)/(last_ts-first_ts):0;
      passed=(valid>=150 && errors==0 && invalid_ts==0 && invalid_size==0 && nonmonotonic==0 && ioctl_errors==0);
      reason=passed?"none":(streamon_failed?"streamon_failed":(ioctl_errors?"ioctl_failed":(total==0?"no_buffers":(errors?"error_buffers":(invalid_ts?"invalid_timestamps":(invalid_size?"invalid_sizes":(nonmonotonic?"nonmonotonic":"insufficient_valid_buffers")))))));
      printf "{\"transport_pass\":%s,\"failure_reason\":\"%s\",\"ioctl_errors\":%d,\"streamon_failed\":%s,\"dequeued\":%d,\"valid\":%d,\"error_buffers\":%d,\"invalid_timestamps\":%d,\"invalid_sizes\":%d,\"nonmonotonic\":%d,\"timestamp_fps\":%.3f}\n", passed?"true":"false",reason,ioctl_errors,streamon_failed?"true":"false",total,valid,errors,invalid_ts,invalid_size,nonmonotonic,fps;
      exit !passed;
    }
  ' "$1"
}

if [[ $# == 0 || ${1:-} == --help ]]; then usage; exit 0; fi
[[ $# == 2 ]] || { usage >&2; exit 2; }
action=$1
if [[ $action == --analyze ]]; then analyze "$2"; exit; fi
[[ $action == --check || $action == --apply ]] || { usage >&2; exit 2; }
sensor_id=$2
[[ $sensor_id =~ ^(9|10|11|12)-004[1-4]$ ]] || { printf 'Unsupported physical id\n' >&2; exit 2; }
driver_dir=/sys/bus/i2c/drivers/sg_imx390
sensor_dir="/sys/bus/i2c/devices/$sensor_id"
expected_name="vi-output, sg_imx390 $sensor_id"
[[ -d $sensor_dir && -d $driver_dir ]] || { printf 'Sensor/driver not present\n' >&2; exit 1; }
[[ -e $driver_dir/bind && -e $driver_dir/unbind ]] || { printf 'No bind/unbind interface\n' >&2; exit 1; }
if [[ -L $sensor_dir/driver && $(readlink -f "$sensor_dir/driver") != "$driver_dir" ]]; then
  printf 'Sensor is bound to an unexpected driver\n' >&2; exit 1
fi

find_video() {
  local path name
  for path in /sys/class/video4linux/video*; do
    [[ -r $path/name ]] || continue
    read -r name < "$path/name"
    if [[ $name == "$expected_name" ]]; then printf '/dev/%s\n' "${path##*/}"; fi
  done
}
snapshot() {
  local path name
  for path in /sys/class/video4linux/video*; do
    [[ -r $path/name ]] || continue
    read -r name < "$path/name"
    printf '/dev/%s %s\n' "${path##*/}" "$name"
  done
}
printf 'Target: %s; device before: %s\n' "$sensor_id" "$(find_video)"
if [[ $action == --check ]]; then
  if [[ -L $sensor_dir/driver ]]; then printf 'Driver bound: sg_imx390\n'; else printf 'Driver currently unbound\n'; fi
  printf 'CHECK ONLY: no reset performed. --apply requires root and idle cameras.\n'
  exit 0
fi
[[ $EUID == 0 ]] || { printf 'Root required: run this command using sudo in the Orin terminal.\n' >&2; exit 2; }
for tool in fuser flock timeout v4l2-ctl awk journalctl; do command -v "$tool" >/dev/null; done
meteor_root=/home/jetson/meteor
exec {infer_lock}>"$meteor_root/out/.dla_pipeline.lock"
flock -n "$infer_lock" || { printf 'METEOR inference is running; stop it first.\n' >&2; exit 1; }
exec {reset_lock}>/run/lock/meteor_camera_recovery.lock
flock -n "$reset_lock" || { printf 'Another recovery is running.\n' >&2; exit 1; }
devices=()
for path in /dev/video* /dev/v4l-subdev* /dev/media*; do
  [[ -c $path ]] && devices+=("$path")
done
if ((${#devices[@]})) && fuser "${devices[@]}"; then
  printf 'Camera/media devices are in use. Stop those clients before rebind.\n' >&2
  exit 1
fi
umask 022
report="$meteor_root/out/camera_recovery_$(date -u +%Y%m%dT%H%M%SZ)_$sensor_id"
mkdir "$report"
printf 'Report: %s\n' "$report"
started=$(date '+%Y-%m-%d %H:%M:%S')
snapshot > "$report/devices_before.txt"
cat /proc/sys/kernel/random/boot_id > "$report/boot_id.txt"
finish() {
  local result=$?
  trap - EXIT
  snapshot > "$report/devices_after.txt" || true
  journalctl -k -b --since "$started" --no-pager > "$report/kernel.log" 2>&1 || true
  printf '%s\n' "$result" > "$report/exit_code.txt"
  if [[ ! -L $sensor_dir/driver ]]; then
    printf 'Sensor remains unbound. See %s; no repeated reset attempted.\n' "$report" >&2
  fi
  exit "$result"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if [[ -L $sensor_dir/driver ]]; then
  printf 'Unbinding %s from sg_imx390\n' "$sensor_id"
  printf '%s' "$sensor_id" > "$driver_dir/unbind"
fi
printf 'Binding %s to sg_imx390\n' "$sensor_id"
printf '%s' "$sensor_id" > "$driver_dir/bind"
[[ -L $sensor_dir/driver ]] || { printf 'Bind did not attach a driver\n' >&2; exit 1; }
video=
for ((attempt=0; attempt<50; ++attempt)); do
  video=$(find_video)
  [[ -n $video ]] && break
  sleep 0.1
done
[[ $video =~ ^/dev/video[0-9]+$ ]] || { printf 'Expected unique video node not found\n' >&2; exit 1; }
printf 'Device after rebind: %s\n' "$video"
printf '%s\n' "$video" > "$report/device.txt"
# This driver can report a successful bind after sensor register writes fail.
# Avoid STREAMON on that known failure path: it also triggered a vb2 warning.
if journalctl -k -b --since "$started" --no-pager > "$report/probe.log" 2>&1; then
  if awk -v target="sg_imx390 $sensor_id:" '
    index($0,target) && /imx390_write_reg:i2c write failed|imx390 write reg cfg error/ { failed=1 }
    END { exit !failed }
  ' "$report/probe.log"; then
    printf '%s\n' '{"transport_pass":false,"failure_reason":"sensor_initialization_failed","capture_attempted":false}' > "$report/transport.json"
    cat "$report/transport.json"
    printf 'Sensor initialization failed after bind; capture skipped. Rebind did not reset MAX96712. Report: %s\n' "$report" >&2
    exit 1
  fi
fi
capture_exit=0
timeout --signal=INT --kill-after=3s 15s v4l2-ctl -d "$video" \
  --set-fmt-video=width=1920,height=1080,pixelformat=UYVY \
  --stream-mmap=4 --stream-count=150 --stream-to=/dev/null --verbose \
  > "$report/capture.log" 2>&1 || capture_exit=$?
analysis_exit=0
analyze "$report/capture.log" > "$report/transport.json" || analysis_exit=$?
cat "$report/transport.json"
printf '%s\n' "$capture_exit" > "$report/capture_exit.txt"
[[ $capture_exit == 0 && $analysis_exit == 0 ]] || {
  printf 'Transport validation failed after rebind. Report: %s\n' "$report" >&2; exit 1;
}
printf 'Transport validation passed. Check a fresh image for color and content before using it for inference.\n'
