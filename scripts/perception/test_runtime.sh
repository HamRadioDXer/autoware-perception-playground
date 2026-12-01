#!/usr/bin/env bash
set -eo pipefail
platform_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$platform_dir"
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 env -u PYTHONPATH .venv/bin/python - <<'PY'
import sys,pytest
sys.path.append('/usr/lib/python3/dist-packages')
raise SystemExit(pytest.main(['backend/tests','--disable-warnings']))
PY
npm --prefix frontend test
npm --prefix frontend run build
