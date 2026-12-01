"""Host coordinator policy tests; native algorithm acceptance is recorded separately."""
import fcntl
import hashlib
import json
import os
from contextlib import nullcontext
from types import SimpleNamespace
from pathlib import Path
import pytest

from app import meteor_runtime as runtime
from app.meteor_resource_guard import verify_limits


def test_rejects_parameter_and_mask_bypass():
    for value in (float('nan'), True, .01, .33, 1):
        with pytest.raises(ValueError):
            runtime.parameters({'parameters': {**runtime.DEFAULTS, 'det2d': value}})
    for req in ({'mode': 'occlusion', 'masked_camera': 'CAM_FRONT_NARROW'},
                {'mode': 'baseline', 'masked_camera': 'CAM_FRONT_LEFT'}, {'mode': 'shell'}):
        with pytest.raises(ValueError):
            runtime.parameters(req)


def test_material_cannot_escape_task(tmp_path):
    root = tmp_path / 'output'; root.mkdir()
    secret = tmp_path / 'private'; secret.write_text('private')
    (root / 'link').symlink_to(secret)
    for name in ('../private', str(secret), 'link'):
        with pytest.raises(ValueError):
            runtime.safe_file(root, name)


def test_cache_keeps_active_entries_and_evicts_lru(tmp_path):
    old, active = (tmp_path / name for name in ('old', 'active'))
    for entry in (old, active):
        entry.mkdir(); (entry / 'raw').write_bytes(b'x' * 20)
    os.utime(old, (1, 1)); os.utime(active, (2, 2))
    (tmp_path / '.locks').mkdir()
    with (tmp_path / '.locks/active.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with runtime.raw_cache(tmp_path, 'new', 40, 20) as target:
            assert not old.exists() and active.exists() and target.exists()
        with pytest.raises(ValueError, match='缓存空间不足'):
            with runtime.raw_cache(tmp_path, 'overflow', 30, 20):
                pass


def test_child_cannot_redirect_host_cache_lock(tmp_path):
    target = tmp_path / 'cache'; target.mkdir()
    cache = target / 'first'; cache.mkdir()
    forbidden = tmp_path / 'forbidden'
    (cache / '.pin').symlink_to(forbidden)
    with runtime.raw_cache(target, 'first', 1000, 0):
        assert not forbidden.exists()
        assert (target / '.locks/first.lock').is_file()
    with pytest.raises(ValueError, match='缓存身份'):
        with runtime.raw_cache(target, '../outside', 1000, 0):
            pass


def test_frame_published_only_after_complete_assets(tmp_path):
    child = tmp_path / 'child'; published = tmp_path / 'published'; published.mkdir()
    frame_dir = child / 'frames/0000'; frame_dir.mkdir(parents=True)
    asset = frame_dir / 'image.jpg'; asset.write_bytes(b'material')
    relative = 'frames/0000/image.jpg'
    data = {'frame_index': 0, 'source_frame_id': 'original-1',
            'assets': {'cameras': {cam: {'rgb': relative} for cam in runtime.VISIBLE}}}
    path = frame_dir / 'frame.json'; path.write_text(json.dumps(data))
    records, hashes = [], {}
    fd = os.open(child, os.O_DIRECTORY)
    try:
        runtime.collect_frames(fd, published, ['original-1'], records, hashes)
        output = published / 'frames/0000/frame.json'
        frame = json.loads(output.read_text())
        assert frame['frame_id'] == 'original-1' and frame['index'] == 0
        assert frame['asset_hashes'][relative] == runtime.sha256_file(asset)
        assert records[0]['sha256'] == hashes[str(output)] == runtime.sha256_file(output)
        # Child mutation cannot change the API material or host-stamped metadata.
        asset.write_bytes(b'changed')
        assert (published / relative).read_bytes() == b'material'
        assert 'frame_id' not in json.loads(path.read_text())
        data['assets']['cameras'][runtime.VISIBLE[0]]['depth'] = 'frames/0000/missing.png'
        path.write_text(json.dumps(data))
        with pytest.raises(FileNotFoundError):
            runtime.collect_frames(fd, published, ['original-1'], [], {})
    finally:
        os.close(fd)


def test_child_reads_reject_links_special_files_and_oversize(tmp_path):
    source = tmp_path / 'child'; source.mkdir()
    secret = tmp_path / 'secret'; secret.write_bytes(b'private')
    (source / 'symlink').symlink_to(secret)
    (source / 'ancestor').symlink_to(tmp_path, target_is_directory=True)
    os.link(secret, source / 'hardlink')
    os.mkfifo(source / 'fifo')
    (source / 'large').write_bytes(b'12345')
    fd = os.open(source, os.O_DIRECTORY)
    try:
        for relative in ('symlink', 'ancestor/secret', 'hardlink', 'fifo', 'large', '../secret'):
            with pytest.raises((ValueError, OSError)):
                runtime.read_child_file(fd, relative, 4)
    finally:
        os.close(fd)


def test_threshold_mode_records_cache_miss_and_mixed_work():
    assert runtime.inference_mode({'raw_inferred_frames': 0, 'raw_reused_frames': 147}, 147) == 'raw_reprocess'
    assert runtime.inference_mode({'raw_inferred_frames': 147, 'raw_reused_frames': 0}, 147) == 'native'
    assert runtime.inference_mode({'raw_inferred_frames': 1, 'raw_reused_frames': 146}, 147) == 'mixed'
    with pytest.raises(ValueError):
        runtime.inference_mode({'raw_inferred_frames': 0, 'raw_reused_frames': 146}, 147)


def test_publication_batch_yields_before_a_ready_sequence_is_exhausted(tmp_path):
    source, published = tmp_path / 'source', tmp_path / 'published'
    source.mkdir(); published.mkdir()
    for index in range(3):
        directory = source / 'frames' / f'{index:04d}'; directory.mkdir(parents=True)
        (directory / 'rgb.jpg').write_bytes(b'complete')
        relative = f'frames/{index:04d}/rgb.jpg'
        runtime.write_json(directory / 'frame.json', {'frame_index': index, 'source_frame_id': str(index),
            'assets': {'cameras': {camera: {'rgb': relative} for camera in runtime.VISIBLE}}})
    fd = os.open(source, os.O_DIRECTORY); records, hashes = [], {}
    try:
        runtime.collect_frames(fd, published, ['0', '1', '2'], records, hashes, max_frames=2)
        assert [record['id'] for record in records] == ['0', '1']
        runtime.collect_frames(fd, published, ['0', '1', '2'], records, hashes, max_frames=2)
        assert [record['id'] for record in records] == ['0', '1', '2']
    finally:
        os.close(fd)


def test_mask_requires_actual_black_input_and_all_other_inputs_unchanged(tmp_path):
    mask = runtime.VISIBLE[0]
    black = hashlib.sha256(bytes(3 * 432 * 768)).hexdigest()
    proof = {'masked_camera_applied': True, 'masked_camera': mask,
             'camera_rgb_chw_sha256': {cam: {'before': 'a' * 64, 'after': black if cam == mask else 'a' * 64} for cam in runtime.CAMERAS}}
    path = tmp_path / 'frame.json'
    path.write_text(json.dumps({'input_proof': proof}))
    result = {'mode': 'occlusion', 'all_19_outputs': True, 'masked_camera_applied': True,
              'raw_inferred_frames': 1, 'raw_reused_frames': 0}
    assert runtime.validate_input_proof([{'path': str(path)}], result, 'occlusion', mask)
    result['raw_reused_frames'] = 1
    with pytest.raises(ValueError, match='重新执行'):
        runtime.validate_input_proof([{'path': str(path)}], result, 'occlusion', mask)
    result['raw_reused_frames'] = 0
    proof['camera_rgb_chw_sha256'][runtime.CAMERAS[0]]['after'] = 'b' * 64
    path.write_text(json.dumps({'input_proof': proof}))
    with pytest.raises(ValueError, match='遮挡条件'):
        runtime.validate_input_proof([{'path': str(path)}], result, 'occlusion', mask)


def test_x86_does_not_silently_execute_cpu(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime.platform, 'machine', lambda: 'x86_64')
    with pytest.raises(ValueError, match='不是 Orin'):
        runtime.execute({}, tmp_path, None)


def test_sandbox_has_private_network_and_only_explicit_material_mounts(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime.shutil, 'which', lambda _: '/usr/bin/bwrap')
    binary, model, scene, out, cache = (tmp_path / n for n in ('native', 'engine', 'scene', 'output', 'cache'))
    cmd = runtime.sandbox_command(binary, {'model.engine': model}, scene, out, cache, ['--mode', 'baseline'])
    assert '--clearenv' in cmd and ('--unshare-all' in cmd or '--unshare-net' in cmd)
    assert str(model) in cmd and '/assets/model.engine' in cmd
    assert str(runtime.ROOT) not in cmd and '/home' not in cmd and '/' not in cmd
    assert '--ro-bind' in cmd and '--bind' in cmd


def test_resource_guard_rejects_missing_or_unbounded_kernel_limits(tmp_path):
    proc = tmp_path / 'proc'; proc.write_text('0::/scope\n')
    directory = tmp_path / 'cgroup/scope'; directory.mkdir(parents=True)
    good = {'memory.max': str(8 * 1024**3), 'memory.swap.max': '0', 'pids.max': '128'}
    for key, value in good.items():
        (directory / key).write_text(value)
    assert verify_limits(proc, directory.parent) == good
    for key, value in [('memory.max', 'max'), ('memory.max', str(9 * 1024**3)),
                       ('memory.swap.max', 'max'), ('memory.swap.max', '1'),
                       ('pids.max', 'max'), ('pids.max', '129')]:
        (directory / key).write_text(value)
        with pytest.raises(ValueError, match='resource isolation'):
            verify_limits(proc, directory.parent)
        (directory / key).write_text(good[key])
    (directory / 'pids.max').unlink()
    with pytest.raises(OSError):
        verify_limits(proc, directory.parent)
    proc.write_text('0::/../escape\n')
    with pytest.raises(ValueError, match='cgroup v2'):
        verify_limits(proc, directory.parent)


def test_resource_scope_wraps_only_child_and_fails_closed(monkeypatch):
    monkeypatch.setattr(runtime.shutil, 'which', lambda _: '/usr/bin/systemd-run')
    cmd = runtime.resource_scope_command(['/usr/bin/bwrap', '--unshare-all'])
    assert '--user' in cmd and '--scope' in cmd
    assert '--property=MemoryMax=8589934592' in cmd and '--property=MemorySwapMax=0' in cmd
    assert '--property=TasksMax=128' in cmd and cmd[-2:] == ['/usr/bin/bwrap', '--unshare-all']
    assert set(runtime.resource_scope_environment()) == {'PATH', 'XDG_RUNTIME_DIR'}
    monkeypatch.setattr(runtime.shutil, 'which', lambda _: None)
    with pytest.raises(ValueError, match='资源隔离不可用'):
        runtime.resource_scope_command(['never-executed'])


def test_instant_child_exit_publishes_final_frame_index(tmp_path, monkeypatch):
    """The last frame may arrive after the final live poll, including one-frame checks."""
    binary = tmp_path / 'native-test'; binary.write_bytes(b'synthetic, never executable')
    plugins = tmp_path / 'plugins'; plugins.mkdir()
    for name in runtime.PLUGINS:
        (plugins / name).write_bytes(b'synthetic')
    scene = tmp_path / 'scene'; scene.mkdir()
    source = scene / 'manifest.json'; source.write_text(json.dumps({'frames': [{'frame': 0}]}))
    directory = tmp_path / 'job'; directory.mkdir()
    section = {'root': str(scene), 'manifest_sha256': runtime.sha256_file(source),
               'file_hashes': {str(source): runtime.sha256_file(source)}, 'frame_ids': ['0']}
    req = {'kind': 'METEOR_MODEL_CHECK', 'runtime_bin': str(binary), 'plugin_root': str(plugins),
           'cache_root': str(tmp_path / 'cache'), 'model': section, 'dataset': section}
    monkeypatch.setattr(runtime.platform, 'machine', lambda: 'aarch64')
    monkeypatch.setattr(runtime.shutil, 'disk_usage', lambda _: SimpleNamespace(free=100 * 1024**3))
    monkeypatch.setattr(runtime, 'installed_identity', lambda *_: {'runtime_sha256': 'test'})
    monkeypatch.setattr(runtime, 'prepare_assets', lambda *_: ({}, {'tensors': {'fixture': 'test'}}))
    monkeypatch.setattr(runtime, 'resource_lock', lambda _: nullcontext())
    monkeypatch.setattr(runtime, 'sandbox_command', lambda *_: ['synthetic-never-executed'])

    class InstantChild:
        returncode = 0

        def __init__(self, *_, **__):
            native = directory / 'sandbox-output'
            (native / 'frames/0000').mkdir(parents=True)
            (native / 'frames/0000/image.png').write_bytes(b'fixture')
            proof = {'masked_camera_applied': False, 'masked_camera': None,
                     'camera_rgb_chw_sha256': {c: {'before': 'a' * 64, 'after': 'a' * 64} for c in runtime.CAMERAS}}
            runtime.write_json(native / 'frames/0000/frame.json', {'frame_index': 0, 'source_frame_id': 0,
                'input_proof': proof, 'assets': {'cameras': {c: {'rgb': 'frames/0000/image.png'} for c in runtime.VISIBLE}}})
            runtime.write_json(native / 'native_result.json', {'status': 'completed', 'mode': 'baseline',
                'tensor_contract': {'fixture': 'test'}, 'all_19_outputs': True, 'masked_camera_applied': False,
                'raw_inferred_frames': 1, 'raw_reused_frames': 0})

        def poll(self):
            return 0

    monkeypatch.setattr(runtime.subprocess, 'Popen', InstantChild)
    result = runtime.execute(req, directory, runtime.Controls(directory))
    live = json.loads((directory / 'live.json').read_text())
    assert result['compatible'] and live['completed_frames'] == 1 and live['latest']['id'] == '0'
    assert live['scorable'] is False  # Only the host worker may grant completion.
