"""Volatile camera liveness must not wait behind large NVMe Bag writes.

Keep the public state pathname stable, but write the tiny live snapshots in
an owned tmpfs directory. These are NOT durable recording evidence.
"""
import hashlib
import os
import stat
from pathlib import Path


def live_status_path(state: Path, name: str, *, memory_root=Path('/dev/shm')) -> Path:
    if name not in [*(f'video{i}.json' for i in range(6)), 'gateway.json']:
        raise ValueError('Unknown live camera status')
    state.mkdir(parents=True, exist_ok=True)
    identity = hashlib.sha256(str(state.resolve()).encode()).hexdigest()[:16]
    live = memory_root / f'atp-camera-live-{os.getuid()}-{identity}'
    live.mkdir(mode=0o700, exist_ok=True)
    info = live.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RuntimeError('Live camera directory must be owned and private')
    target = live / name
    if target.is_symlink():
        raise RuntimeError('Live camera status cannot redirect outside its directory')
    alias = state / name
    temporary = state / (name + '.link-tmp')
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    temporary.replace(alias)
    return target
