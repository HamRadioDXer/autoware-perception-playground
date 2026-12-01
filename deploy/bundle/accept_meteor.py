#!/usr/bin/env python3
"""Exercise EXP10 HTTP contracts and the real sandboxed worker in a fresh QA DB.

All mutable records, jobs, cache, and reports stay under --output. Course models,
course frames, plugins, and the runtime are read from the installed release.
Nothing enables the production feature gate or modifies production student data.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, help='New directory under var/acceptance; never reused')
    p.add_argument('--model-root', type=Path, default=ROOT / 'models/meteor/course')
    p.add_argument('--dataset-root', type=Path, default=ROOT / 'data/meteor/course')
    p.add_argument('--runtime-bin', type=Path, default=ROOT / 'var/meteor/bin/meteor_teaching')
    p.add_argument('--plugin-root', type=Path, default=ROOT / 'var/meteor/lib')
    p.add_argument('--mask-camera', choices=['CAM_FRONT_LEFT', 'CAM_FRONT_WIDE', 'CAM_FRONT_RIGHT', 'CAM_BACK_LEFT', 'CAM_BACK_WIDE', 'CAM_BACK_RIGHT'], default='CAM_FRONT_WIDE')
    p.add_argument('--timeout', type=int, default=3600, help='Seconds allowed for each real job (30..14400)')
    p.add_argument('--dry-run', action='store_true', help='Verify release and sandbox marker without creating records or running engines')
    p.add_argument('--check-schema', action='store_true', help='Check HTTP request schemas only; no installed materials or output needed')
    return p.parse_args()


def main():
    args = arguments()
    sys.path.insert(0, str(ROOT / 'backend'))
    from app.meteor_schemas import Parameters, RunRequest, Comparison
    defaults = {'det2d': .30, 'vehicle': .35, 'vru': .15}
    Parameters.model_validate({'revision': 1, 'model_id': 'course', 'values': defaults})
    RunRequest.model_validate({'revision': 1, 'mode': 'occlusion', 'masked_camera': args.mask_camera})
    Comparison.model_validate({'revision': 1, 'kind': 'threshold', 'run_a': 'a', 'run_b': 'b', 'frame_id': '0', 'observation': 'Acceptance observation'})
    if args.check_schema:
        print(json.dumps({'ok': True, 'scope': 'request schemas only', 'native_execution': False}))
        return
    if args.output is None:
        raise SystemExit('--output is required except with --check-schema')
    output = args.output.expanduser().resolve()
    acceptance_root = (ROOT / 'var/acceptance').resolve()
    if not output.is_relative_to(acceptance_root) or output == acceptance_root or output.exists():
        raise SystemExit('--output must be a new directory below ' + str(acceptance_root))
    from app.config import Settings
    from app.meteor_course import prepare_course, sandbox_ready
    settings = Settings(environment='test', database_url=f'sqlite:///{output / "acceptance.db"}',
        jwt_secret=secrets.token_urlsafe(48), demo_bootstrap=False, data_root=output / 'data',
        config_root=ROOT / 'configs', bag_job_root=output / 'bags', report_pdf_enabled=True,
        meteor_enabled=True, meteor_model_root=args.model_root.resolve(), meteor_dataset_root=args.dataset_root.resolve(),
        meteor_runtime_bin=args.runtime_bin.resolve(), meteor_plugin_root=args.plugin_root.resolve(), meteor_job_timeout_sec=args.timeout)
    ready, reason = sandbox_ready(settings)
    if not ready:
        raise SystemExit('Real engine execution refused: ' + reason)
    course = prepare_course(settings)
    release = {'model_digest': course['model_digest'], 'dataset_digest': course['dataset_digest'],
               'runtime_sha256': course['runtime_sha256'], 'frame_count': len(course['frame_ids'])}
    if args.dry_run:
        print(json.dumps({'ok': True, 'scope': 'material hashes and sandbox marker only', 'native_execution': False, **release}))
        return
    output.mkdir(parents=True, exist_ok=False)
    # app.main creates an unstarted default app at import time. Bind even that
    # unused engine to this isolated DB so an inherited production URL is absent.
    os.environ['APP_DATABASE_URL'] = settings.database_url
    from fastapi.testclient import TestClient
    from fastapi.encoders import jsonable_encoder
    from app.main import create_app
    from app.models import User, Student, Submission
    from app.security import hash_password
    from app.perception_worker import PerceptionWorker
    from app.calibration_runtime import sha256_file
    app = create_app(settings)
    summary = {'experiment': 'EXP10', 'scope': 'isolated HTTP + real sandboxed Orin runtime',
               'succeeded': False, 'native_execution': False, **release, 'jobs': []}
    worker = None
    active = None

    def save(name, value):
        (output / name).write_text(json.dumps(jsonable_encoder(value), ensure_ascii=False, indent=2), encoding='utf-8')

    try:
        with TestClient(app) as client:
            password = secrets.token_urlsafe(24)
            with app.state.session_factory() as db:
                user = User(username='meteor-acceptance', display_name='METEOR 隔离验收',
                    password_hash=hash_password(password), role='student', enabled=True)
                db.add(user); db.flush()
                db.add(Student(user_id=user.id, student_no='QA-METEOR', class_name='隔离验收'))
                db.commit()
            response = client.post('/api/v1/auth/login', json={'username': 'meteor-acceptance', 'password': password})
            response.raise_for_status()
            client.headers['Authorization'] = 'Bearer ' + response.json()['access_token']
            password = None

            def call(method, path, value=None):
                result = client.request(method, '/api/v1' + path, **({'json': value} if value is not None else {}))
                if result.status_code >= 400:
                    raise RuntimeError(f'{method} {path}: {result.status_code} {result.text[:2000]}')
                return result.json()

            available = call('GET', '/experiments/EXP10/availability')
            if available.get('enabled') is not True:
                raise RuntimeError('HTTP availability gate refused: ' + str(available))
            sid = call('POST', '/experiments/EXP10/sessions', {})['id']
            summary['session_id'] = sid
            base = f'/sessions/{sid}/meteor'
            state = call('POST', base + '/preset', {})
            save('initial.json', state)
            worker = PerceptionWorker(settings)
            worker.acquire(); worker.recover(); worker.heartbeat()

            def run(mode, mask=None):
                nonlocal active
                state = call('GET', base)
                body = {'revision': state['revision'], 'mode': mode}
                if mask:
                    body['masked_camera'] = mask
                job = call('POST', base + '/runs', body)
                errors = []
                def execute():
                    try:
                        worker.run_once()
                    except BaseException as exc:
                        errors.append(repr(exc))
                active = threading.Thread(target=execute, name='meteor-acceptance-worker', daemon=True)
                active.start()
                deadline = time.monotonic() + args.timeout + 120
                latest_count = -1
                frame_checked = False
                with (output / f'{mode}-progress.jsonl').open('w') as progress:
                    while active.is_alive():
                        if time.monotonic() >= deadline:
                            worker.stopping = True
                            active.join(timeout=30)
                            raise TimeoutError(mode + ' exceeded acceptance deadline')
                        status = call('GET', base + f'/jobs/{job["id"]}')
                        index = call('GET', base + f'/jobs/{job["id"]}/frames')
                        count = index['completed_frames']
                        if count != latest_count:
                            progress.write(json.dumps({'at': time.time(), 'status': status['status'], 'stage': status['stage'], 'frames': count}) + '\n')
                            progress.flush(); latest_count = count
                            print(f'{mode}: {count}/147 frames; {status["status"]}', flush=True)
                        if count and not frame_checked:
                            frame = call('GET', base + f'/jobs/{job["id"]}/frames/{index["frames"][0]["id"]}')
                            for key in ('bev', 'occupancy_preview'):
                                asset = client.get(frame['assets'][key]); asset.raise_for_status()
                                if len(asset.content) < 100:
                                    raise RuntimeError('Empty native image response')
                            save(mode + '-first-frame.json', frame)
                            frame_checked = True
                        time.sleep(.5)
                active.join(); active = None
                if errors:
                    raise RuntimeError('Acceptance worker failed: ' + str(errors))
                state = call('GET', base)
                job = next(j for j in state['jobs'] if j['id'] == job['id'])
                if job['status'] != 'SUCCEEDED':
                    raise RuntimeError('Real ' + mode + ' failed: ' + str(job))
                run = next(r for r in state['runs'] if r['job_id'] == job['id'])
                if len(run['frame_ids']) != 147 or run['model_digest'] != release['model_digest']:
                    raise RuntimeError('Native completion identity/count mismatch')
                expected_mode = 'raw_reprocess' if mode == 'threshold' else 'native'
                if run['identity'].get('inference_mode') != expected_mode:
                    raise RuntimeError('Native inference mode mismatch: ' + str(run['identity']))
                summary['jobs'].append({'job_id': job['id'], 'run_id': run['id'], 'mode': mode, 'frame_count': len(run['frame_ids']), 'identity': run['identity'], 'metrics': run['metrics']})
                summary['native_execution'] = True
                save(mode + '-state.json', state)
                return run

            default_run = run('baseline')
            state = call('GET', base)
            call('PUT', base + '/parameters', {'revision': state['revision'], 'model_id': 'course', 'values': {**defaults, 'det2d': .50}})
            adjusted = run('threshold')
            frame_id = default_run['frame_ids'][73]

            def compare(kind, changed):
                state = call('GET', base)
                a = call('GET', base + f'/jobs/{default_run["job_id"]}/frames/{frame_id}')
                b = call('GET', base + f'/jobs/{changed["job_id"]}/frames/{frame_id}')
                observation = ('隔离验收：同模型同帧真实输出；A 参数 ' + json.dumps(default_run['parameters'])
                    + '，B 参数 ' + json.dumps(changed['parameters']) + '，遮挡 ' + str(changed.get('masked_camera'))
                    + '；A 交通灯 ' + json.dumps(a.get('traffic_light', {}), ensure_ascii=False)
                    + '；B 交通灯 ' + json.dumps(b.get('traffic_light', {}), ensure_ascii=False)
                    + '。输出差异不代表已测得准确率。')
                call('POST', base + '/comparisons', {'revision': state['revision'], 'kind': kind, 'run_a': default_run['id'],
                     'run_b': changed['id'], 'frame_id': frame_id, 'observation': observation[:2000]})

            compare('threshold', adjusted)
            masked = run('occlusion', args.mask_camera)
            compare('occlusion', masked)
            call('PUT', f'/sessions/{sid}/answers', {'answers': [{'question_id': q['id'], 'answer_text': q['correct']} for q in course['answers']]})
            state = call('GET', base)
            if state['score']['total'] != 100 or not state['acceptance']['can_submit']:
                raise RuntimeError('Complete evidence did not yield expected 100 points: ' + str(state['score']))
            submitted = call('POST', f'/sessions/{sid}/submit')
            repeated = call('POST', f'/sessions/{sid}/submit')
            if submitted['id'] != repeated['id']:
                raise RuntimeError('Submit is not idempotent')
            readonly = client.post('/api/v1' + base + '/runs', json={'revision': state['revision'], 'mode': 'baseline'})
            if readonly.status_code != 409:
                raise RuntimeError('Submitted experiment accepted mutation')
            save('submitted.json', submitted)
            save('final-state.json', call('GET', base))
            with app.state.session_factory() as db:
                submission = db.get(Submission, submitted['id'])
                snapshot = submission.snapshot_json
                if len(snapshot['meteor']['representatives']) != 8 or len(snapshot['meteor']['comparisons']) != 2:
                    raise RuntimeError('Frozen report lacks camera/comparison evidence')
                report = max(submission.reports, key=lambda r: r.version)
                if report.status != 'READY' or not report.pdf_path:
                    raise RuntimeError('Report artifact failure: ' + str(report.error))
                summary['submission_id'] = submission.id
                summary['snapshot_sha256'] = submission.snapshot_sha256
                summary['score'] = submission.auto_score
                summary['report_id'] = report.id
                summary['reports'] = {}
                for kind in ('html', 'pdf'):
                    response = client.get(f'/api/v1/reports/{report.id}/{kind}'); response.raise_for_status()
                    path = output / ('report.' + kind); path.write_bytes(response.content)
                    summary['reports'][kind] = {'path': str(path), 'sha256': sha256_file(path), 'bytes': path.stat().st_size}
            summary['succeeded'] = True
    except BaseException as exc:
        summary['error'] = f'{type(exc).__name__}: {exc}'
        raise
    finally:
        if worker:
            worker.stopping = True
            if active:
                active.join(timeout=60)
            worker.engine.dispose()
            if worker.lock:
                worker.lock.close()
        save('summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
