"""Verify kernel resource controls before entering the model sandbox.

Only the trusted host launches this program. It never loads an engine and must
exec bubblewrap in the same PID so its parent-death handling remains intact.
"""
from pathlib import Path
import os
import sys

MEMORY_MAX = 8 * 1024**3
TASKS_MAX = 128


def verify_limits(proc_cgroup=Path('/proc/self/cgroup'), root=Path('/sys/fs/cgroup')):
    lines = proc_cgroup.read_text().splitlines()
    unified = next((line[3:] for line in lines if line.startswith('0::')), None)
    if unified is None or '..' in Path(unified).parts:
        raise ValueError('METEOR resource isolation unavailable: cgroup v2 required')
    directory = root / unified.lstrip('/')
    limits = {name: (directory / name).read_text().strip()
              for name in ('memory.max', 'memory.swap.max', 'pids.max')}
    for name, maximum in (('memory.max', MEMORY_MAX), ('pids.max', TASKS_MAX)):
        if not limits[name].isdigit() or not 0 < int(limits[name]) <= maximum:
            raise ValueError('METEOR resource isolation unavailable: ' + name)
    if limits['memory.swap.max'] != '0':
        raise ValueError('METEOR resource isolation unavailable: swap must be disabled')
    return limits


def main():
    try:
        verify_limits()
        if len(sys.argv) < 2:
            raise ValueError('METEOR resource isolation: missing sandbox command')
        os.execv(sys.argv[1], sys.argv[1:])
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(125)


if __name__ == '__main__':
    main()
