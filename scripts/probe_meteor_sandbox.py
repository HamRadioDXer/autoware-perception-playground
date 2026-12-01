#!/usr/bin/env python3
"""Exercise the exact production mount policy without loading any engine."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.meteor_runtime import sandbox_command, resource_scope_command, resource_scope_environment, sha256_file, write_json


def main():
    marker = ROOT / "var/meteor/sandbox-ready.json"
    binary = ROOT / "var/meteor/bin/meteor_teaching"
    marker.parent.mkdir(parents=True, exist_ok=True)
    write_json(marker, {"ready": False, "checked_at": datetime.now(timezone.utc).isoformat()})
    if not binary.is_file():
        raise SystemExit("请先构建并安装 METEOR 教学入口")
    with tempfile.TemporaryDirectory(prefix="sandbox-probe-", dir=marker.parent) as temporary:
        base = Path(temporary)
        output, cache, scene = (base / n for n in ("output", "cache", "scene"))
        for path in (output, cache, scene):
            path.mkdir()
        hidden = base / "host-private-sentinel"
        hidden.write_text("host-only")
        cmd = sandbox_command(binary, {}, scene, output, cache, [])
        split = cmd.index("--chdir") + 2
        code = '''
import json, os, pathlib, socket
hidden = pathlib.Path(HIDDEN)
assert not hidden.exists(), 'host path visible'
assert not pathlib.Path('/proc/1/root' + str(hidden)).exists(), 'host proc root visible'
assert not pathlib.Path('/home').exists() or not list(pathlib.Path('/home').iterdir()), 'home visible'
assert all(name == 'lo' for _, name in socket.if_nameindex()), 'host network visible'
assert pathlib.Path('/proc/1/status').exists(), 'private proc missing'
status = dict(line.split(':', 1) for line in pathlib.Path('/proc/self/status').read_text().splitlines() if ':' in line)
assert int(status['CapEff'].strip(), 16) == 0, 'capabilities retained'
assert status.get('NoNewPrivs', '').strip() == '1', 'privilege escalation not disabled'
pathlib.Path('/output/probe-write').write_text('ok')
try:
    pathlib.Path('/scene/forbidden').write_text('forbidden')
except OSError:
    pass
else:
    raise AssertionError('scene writable')
assert set(os.environ) <= {'PATH','HOME','OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','LD_LIBRARY_PATH','CUDA_CACHE_DISABLE','LC_CTYPE'}, 'environment leaked'
print(json.dumps(dict(namespace=True,platform_files_hidden=True,network_isolated=True,output_writable=True)))
'''.replace("HIDDEN", repr(str(hidden)))
        result = subprocess.run(resource_scope_command(cmd[:split] + ["/usr/bin/python3", "-c", code]),
                                capture_output=True, text=True, timeout=30, env=resource_scope_environment())
        if result.returncode:
            raise SystemExit("隔离验证失败，模型执行保持关闭：\n" + result.stderr[-2000:])
        tests = json.loads(result.stdout)
        tests['resource_limits'] = {'memory_max_bytes': 8 * 1024**3, 'swap_max_bytes': 0, 'tasks_max': 128}
        helper = Path(cmd[0]).resolve()
        value = {"ready": True, "runtime_sha256": sha256_file(binary), "helper_path": str(helper),
                 "helper_sha256": sha256_file(helper), "checked_at": datetime.now(timezone.utc).isoformat(),
                 "tests": tests}
        write_json(marker, value)
        print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
