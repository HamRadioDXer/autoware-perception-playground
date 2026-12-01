"""Synthetic power-loss fixtures; no native inference acceptance is claimed."""
import copy
import json
from types import SimpleNamespace
import pytest
from app.calibration_runtime import sha256_file, write_json
from app.errors import DomainValidationError
from app.meteor_course import CAMERAS
from app import meteor_stream


@pytest.fixture
def published(tmp_path):
    settings = SimpleNamespace(data_root=tmp_path)
    expected = [str(i) for i in range(5)]
    job = SimpleNamespace(id='interrupted-job', session_id=42, kind='METEOR_RUN', status='INTERRUPTED',
        payload_json={'dataset': {'frame_ids': expected}, 'model_digest': 'model-fixture', 'dataset_digest': 'dataset-fixture'})
    root = tmp_path / 'perception/jobs' / job.id
    records = []
    for index, frame_id in enumerate(expected):
        directory = root / 'native/frames' / f'{index:04d}'
        directory.mkdir(parents=True)
        image = directory / 'fixture.png'
        image.write_bytes(b'synthetic asset hash fixture')
        relative = str(image.relative_to(root / 'native'))
        assets = {'cameras': {camera: {k: relative for k in ('rgb', 'overlay', 'depth', 'segmentation', 'overlay_2d', 'overlay_3d', 'overlay_path')} for camera in CAMERAS},
                  **{k: relative for k in ('bev', 'bev_semantic', 'bev_full_semantic', 'bev_risk', 'occupancy_preview', 'occupancy_binary')}}
        path = directory / 'frame.json'
        write_json(path, {'frame_id': frame_id, 'index': index, 'assets': assets, 'asset_hashes': {relative: sha256_file(image)}})
        records.append({'id': frame_id, 'index': index, 'path': str(path), 'sha256': sha256_file(path)})
    live = {'version': 1, 'completed_frames': 5, 'total_frames': 5, 'frames': records, 'latest': records[-1], 'scorable': False}
    write_json(root / 'live.json', live)
    return settings, job, root, live


@pytest.mark.parametrize('status', ['INTERRUPTED', 'FAILED', 'CANCELLED'])
@pytest.mark.parametrize('damage', ['empty', 'truncated', 'missing', 'incomplete'])
def test_terminal_torn_index_recovers_only_verified_continuous_prefix(published, status, damage):
    settings, job, root, original = published
    job.status = status
    # A power loss can leave a zero-byte published file followed by intact files.
    (root / 'native/frames/0003/frame.json').write_bytes(b'')
    path = root / 'live.json'
    if damage == 'empty':
        path.write_bytes(b'')
    elif damage == 'truncated':
        path.write_bytes(b'{"frames": [')
    elif damage == 'missing':
        path.unlink()
    else:
        original.update(frames=original['frames'][:2], completed_frames=2, latest=original['frames'][1])
        write_json(path, original)
    value = meteor_stream.live_index(settings, job)
    assert value['completed_frames'] == 3 and value['total_frames'] == 5
    assert [r['id'] for r in value['frames']] == ['0', '1', '2']
    assert value['latest']['id'] == '2'
    assert value['partial_unavailable'] is True and value['scorable'] is False
    assert '不能计分' in value['partial_message']
    assert meteor_stream.public_frame(settings, job, '2')['scorable'] is False


@pytest.mark.parametrize('damage', ['frame_hash', 'asset_hash', 'missing_asset', 'bad_identity', 'invalid_asset_type'])
def test_terminal_readable_index_keeps_original_hash_and_asset_constraints(published, damage):
    settings, job, root, original = published
    frame_path = root / 'native/frames/0001/frame.json'
    if damage in ('frame_hash', 'bad_identity', 'invalid_asset_type'):
        frame = json.loads(frame_path.read_text())
        frame['extra'] = 'changed after publication'
        if damage == 'bad_identity':
            frame['frame_id'] = '3'
        elif damage == 'invalid_asset_type':
            frame['assets']['cameras'][CAMERAS[0]]['rgb'] = None
        write_json(frame_path, frame)
        if damage in ('bad_identity', 'invalid_asset_type'):
            original['frames'][1]['sha256'] = sha256_file(frame_path)
            write_json(root / 'live.json', original)
    elif damage == 'asset_hash':
        (root / 'native/frames/0001/fixture.png').write_bytes(b'altered fixture')
    else:
        (root / 'native/frames/0001/fixture.png').unlink()
    value = meteor_stream.live_index(settings, job)
    assert value['completed_frames'] == 1
    assert value['frames'][0]['id'] == '0'
    assert value['partial_unavailable'] is True


@pytest.mark.parametrize('damage', ['empty', 'missing', 'incomplete'])
def test_succeeded_never_uses_partial_recovery(published, damage):
    settings, job, root, original = published
    job.status = 'SUCCEEDED'
    path = root / 'live.json'
    if damage == 'empty':
        path.write_bytes(b'')
    elif damage == 'missing':
        path.unlink()
    else:
        original.update(frames=original['frames'][:2], completed_frames=2, latest=original['frames'][1])
        write_json(path, original)
    with pytest.raises(DomainValidationError):
        meteor_stream.live_index(settings, job)


def test_running_index_does_not_hash_all_published_frames(published, monkeypatch):
    settings, job, root, _ = published
    job.status = 'RUNNING'
    (root / 'native/frames/0003/frame.json').write_bytes(b'')
    def no_hash(*args):
        pytest.fail('RUNNING index polling must not rehash all published materials')
    monkeypatch.setattr(meteor_stream, 'sha256_file', no_hash)
    assert meteor_stream.live_index(settings, job)['completed_frames'] == 5


def test_terminal_cache_is_scoped_bounded_and_reads_still_verify(published, monkeypatch):
    settings, job, root, _ = published
    monkeypatch.setattr(meteor_stream.time, 'monotonic', lambda: 600.)
    assert meteor_stream.live_index(settings, job)['completed_frames'] == 5
    checks = []
    original_hash = meteor_stream.sha256_file
    def count_hash(path):
        checks.append(path)
        return original_hash(path)
    monkeypatch.setattr(meteor_stream, 'sha256_file', count_hash)
    assert meteor_stream.live_index(settings, job)['completed_frames'] == 5
    assert checks == []
    # A cached terminal index does not bypass the selected frame's hash check.
    path = root / 'native/frames/0000/frame.json'
    frame = json.loads(path.read_text()); frame['tampered'] = True
    write_json(path, frame)
    with pytest.raises(DomainValidationError, match='哈希'):
        meteor_stream.frame_record(settings, job, '0')
    job.payload_json['model_digest'] = 'different-material-identity'
    assert meteor_stream.live_index(settings, job)['completed_frames'] == 0
    for index in range(40):
        other = copy.deepcopy(job)
        other.id = f'other-job-{index}'
        assert meteor_stream.live_index(settings, other)['completed_frames'] == 0
    assert len(meteor_stream._partial_cache) <= 32


def test_succeeded_frame_damage_is_rejected(published):
    settings, job, root, _ = published
    job.status = 'SUCCEEDED'
    (root / 'native/frames/0000/frame.json').write_bytes(b'')
    with pytest.raises(DomainValidationError):
        meteor_stream.public_frame(settings, job, '0')
