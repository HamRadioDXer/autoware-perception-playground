#!/usr/bin/env python3
"""Download pinned Jetson wheels, or verify the same files copied offline."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import urllib.request


def sha256(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def fetch(item, directory, offline=False):
    name = item['name']
    if Path(name).name != name or not name.endswith('.whl'):
        raise ValueError('Wheel name must be a plain filename')
    target = directory / name
    if target.exists():
        if sha256(target) != item['sha256']:
            raise ValueError(f'Cached wheel hash mismatch: {target}')
        return target
    if offline:
        raise FileNotFoundError(f'Copy the pinned wheel to {target} before offline installation')
    directory.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix('.download')
    try:
        with urllib.request.urlopen(item['url'], timeout=60) as source, temporary.open('wb') as out:
            for block in iter(lambda: source.read(1024 * 1024), b''):
                out.write(block)
        if sha256(temporary) != item['sha256']:
            raise ValueError(f'Downloaded wheel hash mismatch: {name}')
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    manifest = json.loads(Path(__file__).with_name('jetson-wheels.json').read_text())
    for item in manifest['wheels']:
        path = fetch(item, args.directory, args.offline or os.environ.get('PIP_NO_INDEX') == '1')
        print(f'Verified {path.name}: {item["sha256"]}', flush=True)


if __name__ == '__main__':
    main()
