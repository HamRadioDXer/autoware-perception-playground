#!/usr/bin/env python3
"""Run a native build with fail-closed resource monitoring and child cleanup."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def sample_resources():
    temperatures = {}
    for zone in Path('/sys/class/thermal').glob('thermal_zone*'):
        name = (zone / 'type').read_text().strip()
        # Inactive CV zones on Jetson can return EAGAIN or a short sysfs read.
        # CPU/GPU are required; unavailable optional zones are never read.
        if name not in {'cpu-thermal', 'gpu-thermal'}:
            continue
        try:
            temperatures[name] = int((zone / 'temp').read_text()) / 1000
        except (OSError, ValueError, TypeError) as error:
            raise RuntimeError(f'Cannot monitor {name}: {error}') from error
    if set(temperatures) != {'cpu-thermal', 'gpu-thermal'}:
        raise RuntimeError('Required Jetson CPU/GPU temperature sensors are unavailable')
    available = next(int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
                     if line.startswith('MemAvailable:')) / 1024
    return {'temperatures_c': temperatures, 'available_mib': available}


def stop_child(child):
    if child is None or child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.wait()
    except ProcessLookupError:
        child.wait()


def run_guarded(command, metrics, *, timeout=900, max_temperature=86,
                min_available_mib=3072, sampler=sample_resources, interval=1):
    metrics = Path(metrics)
    metrics.parent.mkdir(parents=True, exist_ok=True)
    result_path = metrics.with_suffix('.result.json')
    started = time.monotonic()
    result = {'status': 'running', 'command': command, 'pid': os.getpid(),
              'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
              'started_at': time.time(), 'peak_temperature_c': 0,
              'minimum_available_mib': None}
    def save():
        temporary = result_path.with_suffix('.json.tmp')
        with temporary.open('w') as file:
            json.dump(result, file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(result_path)
    child = None
    save()
    try:
        with metrics.open('w', buffering=1) as log:
            while True:
                measurement = sampler()
                elapsed = time.monotonic() - started
                temperature = max(measurement['temperatures_c'].values())
                available = measurement['available_mib']
                result['peak_temperature_c'] = max(result['peak_temperature_c'], temperature)
                previous = result['minimum_available_mib']
                result['minimum_available_mib'] = available if previous is None else min(previous, available)
                log.write(json.dumps({'elapsed_seconds': elapsed, **measurement}) + '\n')
                log.flush()
                os.fsync(log.fileno())
                if temperature >= max_temperature:
                    raise RuntimeError(f'Thermal guard: {temperature:.1f} C >= {max_temperature} C')
                if available < min_available_mib:
                    raise RuntimeError(f'Memory guard: {available:.0f} MiB < {min_available_mib} MiB')
                if elapsed >= timeout:
                    result['status'] = 'timed_out'
                    raise RuntimeError(f'Native task exceeded {timeout} seconds')
                if child is None:
                    child = subprocess.Popen(command, start_new_session=True)
                    result['child_pid'] = child.pid
                    save()
                returncode = child.poll()
                if returncode is not None:
                    result.update(status='succeeded' if returncode == 0 else 'failed',
                                  returncode=returncode)
                    break
                time.sleep(interval)
    except BaseException as error:
        if result['status'] == 'running':
            result['status'] = 'interrupted' if isinstance(error, (KeyboardInterrupt, SystemExit)) else 'failed'
        result.update(error=str(error), returncode=124 if result['status'] == 'timed_out' else 125)
    finally:
        stop_child(child)
        result.update(finished_at=time.time(), elapsed_seconds=round(time.monotonic() - started, 3))
        save()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--metrics', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=900)
    parser.add_argument('--max-temperature', type=float, default=86)
    parser.add_argument('--min-available-mib', type=int, default=3072)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command or args.timeout <= 0 or args.min_available_mib <= 0:
        parser.error('A command and positive resource limits are required')
    # A graceful service stop must not orphan the CUDA build process.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    result = run_guarded(command, args.metrics, timeout=args.timeout,
                         max_temperature=args.max_temperature, min_available_mib=args.min_available_mib)
    print(json.dumps(result), flush=True)
    return result['returncode']


if __name__ == '__main__':
    sys.exit(main())
