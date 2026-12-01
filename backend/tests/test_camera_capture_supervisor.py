"""Exercise hot-availability/retry without accessing hardware or changing services."""
import importlib.util
import json
import signal
import pytest
from pathlib import Path
from types import SimpleNamespace


@pytest.mark.parametrize("fail_first", [False, True])
def test_reserved_waits_for_link_and_latches_driver_failure(tmp_path,monkeypatch,fail_first):
    module_path=Path(__file__).resolve().parents[2]/'deploy/camera_preview/control.py'
    spec=importlib.util.spec_from_file_location('camera_control_under_test',module_path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    m.STATE=tmp_path
    memory=tmp_path/'memory';memory.mkdir()
    original_live=m.live_status_path
    monkeypatch.setattr(m,'live_status_path',lambda state,name:original_live(state,name,memory_root=memory))
    monkeypatch.setattr(m,'boot_link_present',lambda c:clock[0]>=101)
    clock=[100.0];handlers={};children=[];states=[]
    exists=Path.exists;read=Path.read_text;replace=Path.replace
    monkeypatch.setattr(m.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(m.time,'monotonic_ns',lambda:int(clock[0]*1e9))
    monkeypatch.setattr(m.signal,'signal',lambda sig,fn:handlers.setdefault(sig,fn))
    monkeypatch.setattr(Path,'exists',lambda p:clock[0]>=101 if str(p)=='/dev/video4' else exists(p))
    monkeypatch.setattr(Path,'read_text',lambda p,*a,**k:'vi-output, sg_imx390 10-0041' if str(p)=='/sys/class/video4linux/video4/name' else read(p,*a,**k))
    def moved(p,dest):
        if str(dest).endswith('video4.error.json'):states.append(json.loads(read(p))['state'])
        return replace(p,dest)
    monkeypatch.setattr(Path,'replace',moved)
    monkeypatch.setattr(m.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=1))
    class Child:
        def __init__(self,args,**kwargs):
            assert args[args.index('--device')+1]=='/dev/video4'
            self.pid=1234;self.code=None;self.started=clock[0];self.terminated=False
            children.append(self)
            if not fail_first:
                (tmp_path/'video4.json').write_text(json.dumps(dict(pid=self.pid,valid_frames=10,valid_monotonic_ns=int(clock[0]*1e9))))
        def poll(self):return self.code
        def terminate(self):self.terminated=True;self.code=0
        def kill(self):raise AssertionError('graceful termination should suffice')
        def wait(self,**kwargs):return self.code
    monkeypatch.setattr(m.subprocess,'Popen',Child)
    def sleep(seconds):
        clock[0]+=seconds
        assert clock[0]<200,'supervisor failed to stop'
        if children and clock[0]>=children[0].started+(35 if fail_first else 1):
            handlers[signal.SIGTERM]()
    monkeypatch.setattr(m.time,'sleep',sleep)
    m.capture('video4')
    assert len(children)==1 and children[0].terminated
    if fail_first:
        assert 'capture_error' in states # latched instead of repeatedly reinitializing CSI
    assert states[0]=='waiting_camera' and states[-1]=='stopped'
    assert (tmp_path/'video4.json').exists() is (not fail_first)


@pytest.mark.parametrize('mask,old_boot,expected', [(0,False,False),(1,False,True),(2,False,False),(1,True,None),(255,False,None)])
def test_boot_link_gate_is_bound_to_current_boot(monkeypatch,mask,old_boot,expected):
    module_path=Path(__file__).resolve().parents[2]/'deploy/camera_preview/control.py'
    spec=importlib.util.spec_from_file_location('camera_gate_under_test',module_path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip().replace('-','')
    raw=json.dumps({'_BOOT_ID':'previous' if old_boot else boot,'MESSAGE':f'max96712 10-0029: max96712_probe: success, des channel = b, ser lock_mask = {mask}'})
    monkeypatch.setattr(m.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=0,stdout=raw))
    assert m.boot_link_present({'reserved':True,'presence':{'i2c_bus':10,'deserializer_address':'0029','link':0}}) is expected
    assert m.boot_link_present({'reserved':True}) is None


def test_live_status_atomic_updates_preserve_public_path_and_isolation(tmp_path):
    import importlib.util
    source=Path(__file__).resolve().parents[2]/'deploy/camera_preview/runtime_state.py'
    spec=importlib.util.spec_from_file_location('live_status_test',source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    memory=tmp_path/'memory';memory.mkdir()
    state=tmp_path/'deployment/state'
    target=module.live_status_path(state,'video0.json',memory_root=memory)
    target.write_text('{"captured":1}')
    assert (state/'video0.json').is_symlink()
    assert target.parent.stat().st_mode & 0o777 == 0o700
    update=target.with_suffix('.tmp');update.write_text('{"captured":2}');update.replace(target)
    assert json.loads((state/'video0.json').read_text())['captured']==2
    other=module.live_status_path(tmp_path/'other/state','video0.json',memory_root=memory)
    assert other.parent!=target.parent
    target.unlink();target.symlink_to(tmp_path/'unrelated')
    with pytest.raises(RuntimeError):module.live_status_path(state,'video0.json',memory_root=memory)
    with pytest.raises(ValueError):module.live_status_path(state,'../secret',memory_root=memory)
