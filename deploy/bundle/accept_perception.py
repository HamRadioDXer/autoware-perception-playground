#!/usr/bin/env python3
"""Run real EXP06/08 HTTP acceptance with a fresh, isolated database and worker."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time

import httpx
from assets import relocate

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experiment', choices=['EXP06', 'EXP08'])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    relative = Path('perception/preset' if args.experiment == 'EXP06' else 'perception/fusion/preset')
    source = ROOT / 'data' / relative
    if not (source / 'release.json').is_file():
        raise RuntimeError('Publish a valid measured course before HTTP acceptance')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    data = output / 'data'
    preset = data / relative
    preset.mkdir(parents=True)
    # The API rejects frames outside its own data root. Hard-link immutable
    # material bytes into the isolated installation, then relocate its manifest.
    # Reference measurements remain unchanged; only path-dependent manifest
    # identity changes, exactly as on a fresh course-material installation.
    manifest = json.loads((source / 'manifest.json').read_text())
    paths = set()

    def material_paths(value):
        if isinstance(value, dict):
            for key, item in value.items():
                material_paths(key)
                material_paths(item)
        elif isinstance(value, list):
            for item in value:
                material_paths(item)
        elif isinstance(value, str) and value.startswith(str(source) + '/'):
            path = Path(value)
            if path.is_file():
                paths.add(path)

    material_paths(manifest)
    for path in sorted(paths):
        if not path.resolve().is_relative_to(source.resolve()):
            raise ValueError('Course material escapes its source directory')
        target = preset / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(path, target)
        except OSError:
            shutil.copy2(path, target)
    manifest_path = preset / 'manifest.json'
    manifest_path.write_text(json.dumps(relocate(manifest, str(source), str(preset)), ensure_ascii=False, sort_keys=True))
    release = json.loads((source / 'release.json').read_text())
    release['manifest_sha256'] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    (preset / 'release.json').write_text(json.dumps(release, ensure_ascii=False, indent=2))
    engines = ROOT / 'data/perception/engines'
    engines.mkdir(parents=True, exist_ok=True)
    (data / 'perception/engines').symlink_to(engines, target_is_directory=True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    env = dict(os.environ, APP_ENVIRONMENT='test', APP_DEMO_BOOTSTRAP='true',
               APP_JWT_SECRET=secrets.token_urlsafe(48),
               APP_DATABASE_URL=f'sqlite:///{output / "acceptance.db"}',
               APP_DATA_ROOT=str(data), APP_CONFIG_ROOT=str(ROOT / 'configs'),
               APP_BAG_JOB_ROOT=str(output / 'bags'), APP_REPORT_PDF_ENABLED='true',
               APP_BACKEND_PYTHON=sys.executable, PYTHONPATH=str(ROOT / 'backend'),
               ROS_LOCALHOST_ONLY='1')
    processes = []
    logs = []

    def spawn(name, command):
        log = (output / (name + '.log')).open('wb')
        logs.append(log)
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        processes.append(process)
        return process

    summary = {'experiment': args.experiment, 'scope': 'isolated HTTP offline acceptance',
               'hardware_tested': False, 'succeeded': False}
    try:
        server = spawn('server', [sys.executable, '-m', 'uvicorn', 'app.main:app',
                                 '--host', '127.0.0.1', '--port', str(port)])
        with httpx.Client(base_url=origin, timeout=30, trust_env=False) as client:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError('Isolated backend exited; see server.log')
                try:
                    if client.get('/health', timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.25)
            else:
                raise TimeoutError('Isolated backend did not become healthy')
            worker = spawn('worker', [sys.executable, '-m', 'app.perception_worker'])
            if args.experiment == 'EXP06':
                command = [sys.executable, 'scripts/perception/verify_course.py',
                           '--api', origin + '/api/v1', '--output', str(output / 'results')]
            else:
                token = client.post('/api/v1/auth/login', json={'username': 'student01', 'password': 'Student01!'}).raise_for_status().json()['access_token']
                client.headers['Authorization'] = 'Bearer ' + token
                sid = client.post('/api/v1/experiments/EXP08/sessions', json={}).raise_for_status().json()['id']
                client.post(f'/api/v1/sessions/{sid}/fusion/preset', json={}).raise_for_status()
                summary['session_id'] = sid
                command = [sys.executable, 'scripts/accept_exp08_offline.py', '--session', str(sid),
                           '--origin', origin, '--output', str(output / 'results.json')]
            acceptance = spawn('acceptance', command)
            deadline = time.monotonic() + 4 * 3600
            while acceptance.poll() is None:
                if worker.poll() is not None or server.poll() is not None:
                    raise RuntimeError('Acceptance service exited; see server/worker logs')
                if time.monotonic() > deadline:
                    raise TimeoutError('Offline HTTP acceptance exceeded four hours')
                time.sleep(1)
            if acceptance.returncode:
                raise RuntimeError('Offline acceptance failed; see acceptance.log')
            if args.experiment == 'EXP08':
                retry = client.post(f'/api/v1/sessions/{sid}/fusion/retry', json={}).raise_for_status().json()
                base = f'/api/v1/sessions/{retry["id"]}/fusion'
                client.post(base + '/preset', json={}).raise_for_status()

                def launch_partial():
                    overview = client.get(base).raise_for_status().json()
                    job = client.post(base + '/runs', json={'revision': overview['revision'],
                        'node': 'prediction', 'mode': 'clip', 'baseline': True}).raise_for_status().json()
                    deadline = time.monotonic() + 180
                    while time.monotonic() < deadline:
                        index = client.get(base + f'/jobs/{job["id"]}/frames').raise_for_status().json()
                        if index['completed_frames'] >= 3:
                            return job, index['completed_frames']
                        if index['status'] not in ('QUEUED', 'RUNNING'):
                            raise RuntimeError('Recovery probe ended before partial frames: ' + str(index))
                        time.sleep(.2)
                    raise TimeoutError('No partial frames for recovery probe')

                def terminal(job, expected, timeout=60):
                    deadline = time.monotonic() + timeout
                    while time.monotonic() < deadline:
                        overview = client.get(base).raise_for_status().json()
                        item = next(j for j in overview['jobs'] if j['id'] == job['id'])
                        if item['status'] not in ('RUNNING', 'QUEUED'):
                            assert item['status'] == expected, item
                            published = any(r['job_id'] == job['id'] for r in overview['runs'])
                            assert published == (expected == 'SUCCEEDED')
                            assert not overview['acceptance']['completed']
                            return {'job_id': job['id'], 'status': item['status'], 'published_run': published,
                                    'error': item.get('error')}
                        time.sleep(.3)
                    raise TimeoutError('Recovery task did not reach its terminal state')

                recovery = {'retry_session_id': retry['id'], 'parent_session_id': sid}
                job, count = launch_partial()
                client.post(base + f'/jobs/{job["id"]}/cancel', json={}).raise_for_status()
                recovery['cancel'] = {**terminal(job, 'CANCELLED'), 'partial_frames': count}
                job, count = launch_partial()
                worker.terminate()
                recovery['interruption'] = {**terminal(job, 'INTERRUPTED'), 'partial_frames': count}
                worker.wait(timeout=30)
                old_pid = worker.pid
                worker = spawn('worker-restarted', [sys.executable, '-m', 'app.perception_worker'])
                job, count = launch_partial()
                recovery['resumed'] = {**terminal(job, 'SUCCEEDED', timeout=900),
                                       'old_worker_pid': old_pid, 'new_worker_pid': worker.pid}
                (output / 'recovery.json').write_text(json.dumps(recovery, ensure_ascii=False, indent=2))
                summary['recovery'] = recovery
            summary['succeeded'] = True
    except BaseException as exc:
        summary['error'] = str(exc)
        raise
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        for log in logs:
            log.close()
        (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
