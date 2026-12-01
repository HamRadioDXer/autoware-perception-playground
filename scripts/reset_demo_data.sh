#!/usr/bin/env bash
set -euo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$platform_dir/scripts/reset_demo_data.py" "$@"

