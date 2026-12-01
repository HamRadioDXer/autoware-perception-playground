#!/usr/bin/env python3
"""Delete only generated demo state after an explicit confirmation flag."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true", help="confirm deletion")
    args = parser.parse_args()
    if not args.yes:
        parser.error("refusing to reset without --yes")

    root = Path(__file__).resolve().parents[1]
    data = (root / "data").resolve()
    if data.parent != root or data.name != "data":
        raise RuntimeError(f"unsafe data path: {data}")

    for name in ("experiments", "reports", "evidence"):
        target = data / name
        if target.exists():
            for child in target.iterdir():
                if child.name == ".gitkeep":
                    continue
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
    default_db = data / "platform.db"
    if default_db.is_file():
        default_db.unlink()
    for db in (root / "backend").glob("*.db"):
        db.unlink()
    print(f"demo database and generated files removed under {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
