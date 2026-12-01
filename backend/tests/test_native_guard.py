import importlib.util
import json
from pathlib import Path
import sys

spec=importlib.util.spec_from_file_location('native_guard',Path(__file__).resolve().parents[2]/'deploy/bundle/guarded_process.py')
guard=importlib.util.module_from_spec(spec);spec.loader.exec_module(guard)


def good():
    return {'temperatures_c':{'cpu-thermal':60,'gpu-thermal':55},'available_mib':10000}


def test_guard_preserves_success_and_native_failure(tmp_path):
    for code in [0,7]:
        result=guard.run_guarded([sys.executable,'-c',f'raise SystemExit({code})'],tmp_path/f'{code}.jsonl',sampler=good,interval=.01)
        assert result['returncode']==code
        assert result['status']==('succeeded' if code==0 else 'failed')
        assert json.loads((tmp_path/f'{code}.result.json').read_text())==result


def test_guard_rejects_hot_start_before_launch(tmp_path):
    marker=tmp_path/'launched'
    hot=lambda:{**good(),'temperatures_c':{'cpu-thermal':89,'gpu-thermal':55}}
    result=guard.run_guarded([sys.executable,'-c',f'open({str(marker)!r},"w").close()'],tmp_path/'hot.jsonl',sampler=hot)
    assert result['status']=='failed' and 'Thermal guard' in result['error']
    assert not marker.exists() and 'child_pid' not in result


def test_guard_sensor_failure_stops_child(tmp_path):
    calls=0
    def sampler():
        nonlocal calls
        calls+=1
        if calls>1:raise TypeError('unreadable sysfs sensor')
        return good()
    result=guard.run_guarded([sys.executable,'-c','import time;time.sleep(60)'],tmp_path/'sensor.jsonl',sampler=sampler,interval=.01)
    assert result['status']=='failed' and 'unreadable sysfs' in result['error']
    assert not Path(f"/proc/{result['child_pid']}").exists()


def test_guard_timeout_stops_child(tmp_path):
    result=guard.run_guarded([sys.executable,'-c','import time;time.sleep(60)'],tmp_path/'timeout.jsonl',sampler=good,timeout=.04,interval=.01)
    assert result['status']=='timed_out' and result['returncode']==124
    assert not Path(f"/proc/{result['child_pid']}").exists()
