import json
import os
import time
from pathlib import Path

import pytest

from app.config import Settings
from app.native_camera_checks import camera_rows, descriptors
from app.services.device import DeviceBridge
from app.exp01_report import freeze_definition


@pytest.fixture
def native(tmp_path, monkeypatch):
    settings = Settings(camera_check_provider='native_hub', camera_preview_root=tmp_path,
                        agent_snapshot_path=tmp_path/'missing-ros')
    monkeypatch.setattr('app.native_camera_checks.device_name', lambda channel: f'vi-output, sg_imx390 9-004{int(channel[-1])+1}')
    for i in range(4):
        write(settings, i)
    return settings


def write(s, i, **changes):
    now=time.monotonic_ns()
    data=dict(schema=2, device=f'/dev/video{i}', test_source=False,
              pid=os.getpid(), boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
              start_ticks=Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19],
              updated_monotonic_ns=now, capture_monotonic_ns=now, encode_monotonic_ns=now,
              valid_monotonic_ns=now, health_monotonic_ns=now, captured=300, valid_frames=290,
              source_width=1920, source_height=1080, capture_fps=30, encode_fps=0,
              encoded=0, health_flags=1, mean_luma=100)
    data.update(changes)
    (s.camera_preview_root/f'video{i}.json').write_text(json.dumps(data))
    return data


def test_native_capture_independent_of_ros_encoder_browser(native):
    snapshot=DeviceBridge(native).read_snapshot()
    cameras=snapshot['sensors'][:4]
    assert [r['sensor_id'] for r in cameras]==['video0','video1','video2','video3']
    assert all(r['online'] and r['quality']=='PASS' for r in cameras)
    assert all(r['latency_ms'] is None and r['time_offset_ms'] is None for r in cameras)
    assert all(r['online'] is None for r in snapshot['sensors'][4:])
    sync=DeviceBridge(native).time_sync_result()
    assert not sync['passed'] and sync['max_offset_ms'] is None
    assert sync['reason']=='NATIVE_CAMERA_SYNC_UNVERIFIED'
    assert len([r for r in freeze_definition(native)['sensors'] if r['sensor_type']=='camera'])==6
    nodes=DeviceBridge(native).topology()['nodes']
    assert all(n['unplaced'] for n in nodes if n['type']=='camera')
    assert all(not r['required'] and r['reserved'] for r in snapshot['sensors'][4:6])


@pytest.mark.parametrize('change,expected', [
    ({'test_source':True},'UNKNOWN'), ({'device':'/dev/video3'},'UNKNOWN'),
    ({'boot_id':'previous'},'UNKNOWN'), ({'start_ticks':'old'},'UNKNOWN'),
    ({'schema':1},'UNKNOWN'), ({'capture_fps':'NaN'},'UNKNOWN'),
    ({'source_width':1280},'FAIL'), ({'health_flags':0},'UNKNOWN'),
    ({'health_flags':3},'WARNING'), ({'health_flags':5},'WARNING'),
    ({'capture_fps':15},'WARNING'), ({'mean_luma':'NaN'},'UNKNOWN'), ({'valid_frames':9999},'UNKNOWN'), ({'capture_monotonic_ns':1},'FAIL'),
    ({'valid_monotonic_ns':1},'FAIL'), ({'health_monotonic_ns':1},'FAIL'),
])
def test_invalid_native_evidence_never_passes(native,change,expected):
    write(native,0,**change)
    assert camera_rows(native)[0]['quality']==expected


def test_no_progress_and_restarted_stream_rejected(native,monkeypatch):
    monkeypatch.setattr('app.native_camera_checks.time.sleep',lambda _:None)
    assert all(r['quality']=='FAIL' for r in camera_rows(native,sample=True)[:4])


def test_observation_window_and_ros_unchanged(native,monkeypatch):
    # Deterministic backend sampling window using current-process identity.
    clock=time.monotonic_ns()
    monkeypatch.setattr('app.native_camera_checks.time.monotonic_ns',lambda:clock)
    for i in range(4):write(native,i)
    def advance(_):
        nonlocal clock
        clock+=1_250_000_000
        for i in range(4):write(native,i,captured=338,valid_frames=328)
    monkeypatch.setattr('app.native_camera_checks.time.sleep',advance)
    rows=camera_rows(native,sample=True)
    assert all(r['quality']=='PASS' and r['detail_json']['observation']['captured_delta']==38 for r in rows[:4])
    assert not DeviceBridge(native).connectivity_result()['passed'] # Other devices still absent.
    legacy=native.model_copy(update={'camera_check_provider':'ros2'})
    assert len([r for r in DeviceBridge(legacy).read_snapshot()['sensors'] if r['sensor_type']=='camera'])==6
    assert all(r['online'] is None for r in DeviceBridge(legacy).read_snapshot()['sensors'])


def test_bad_configuration_and_device_identity(native,monkeypatch):
    monkeypatch.setattr('app.native_camera_checks.device_name',lambda _: 'other-camera')
    assert all(r['quality']=='UNKNOWN' for r in camera_rows(native))
    bad=native.model_copy(update={'camera_check_config':native.camera_preview_root/'absent.yaml'})
    assert len(camera_rows(bad))==6 and all(r['quality']=='UNKNOWN' for r in camera_rows(bad))
