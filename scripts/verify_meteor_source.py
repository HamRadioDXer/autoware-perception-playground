#!/usr/bin/env python3
"""Read-only check of original METEOR material/source hashes captured before copying."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    baseline = ROOT / 'var/deployment/meteor/original-source-before.json'
    value = json.loads(baseline.read_text())
    files = value.get('files', value.get('file_hashes', value))
    if not files:
        raise SystemExit('No original source hash inventory found')
    errors = []
    for name, expected in files.items():
        try:
            digest = hashlib.sha256()
            with Path(name).open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            if digest.hexdigest() != expected:
                errors.append(name)
        except OSError:
            errors.append(name)
    report = {'checked_files': len(files), 'unchanged': not errors, 'changed_or_missing': errors}
    output = ROOT / 'var/deployment/meteor/original-source-after.json'
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
