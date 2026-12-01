"""Packaging boundaries matter: archives must not install unverified data."""
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import hashlib
import pytest

spec=importlib.util.spec_from_file_location('bundle_assets',Path(__file__).resolve().parents[2]/'deploy/bundle/assets.py')
assets=importlib.util.module_from_spec(spec);spec.loader.exec_module(assets)

def archive(tmp_path, name='models/yolo/yolo26n.pt', content=b'model', digest=None):
    p=tmp_path/'fixture.tar.gz'
    manifest={'format':1,'kind':'models','source_platform_root':'/old/root','files':{name:{
        'sha256':digest or hashlib.sha256(content).hexdigest(),'bytes':len(content)}}}
    with tarfile.open(p,'w:gz') as tar:
        for n,b in [(name,content),('ASSET-MANIFEST.json',json.dumps(manifest).encode())]:
            m=tarfile.TarInfo(n);m.size=len(b);tar.addfile(m,io.BytesIO(b))
    return p

def test_assets_verified_and_idempotent(tmp_path):
    a=archive(tmp_path);root=tmp_path/'installation'
    assets.install(a,root);assets.install(a,root)
    assert (root/'models/yolo/yolo26n.pt').read_bytes()==b'model'
    assert json.loads((root/'var/deployment/models-assets.json').read_text())['status']=='succeeded'

def test_corrupt_assets_never_install(tmp_path):
    root=tmp_path/'installation'
    with pytest.raises(ValueError,match='hash mismatch'):assets.install(archive(tmp_path,digest='0'*64),root)
    assert not (root/'models').exists()

@pytest.mark.parametrize('name',['../escaped','/tmp/escaped','models/../../escaped','backend/app/main.py'])
def test_archive_path_boundary(tmp_path,name):
    with pytest.raises(ValueError,match='Unsafe'):assets.install(archive(tmp_path,name=name),tmp_path/'installation')

def test_existing_symlink_cannot_escape(tmp_path):
    root=tmp_path/'installation';root.mkdir();outside=tmp_path/'outside';outside.mkdir()
    (root/'models').symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError,match='escapes'):assets.install(archive(tmp_path),root)
    assert not list(outside.iterdir())

def test_existing_changed_assets_preserved(tmp_path):
    root=tmp_path/'installation';path=root/'models/yolo/yolo26n.pt';path.parent.mkdir(parents=True);path.write_bytes(b'custom')
    with pytest.raises(ValueError,match='Existing different'):assets.install(archive(tmp_path),root)
    assert path.read_bytes()==b'custom'

def test_relocation_changes_only_owned_paths():
    result=assets.relocate({'path':'/old/root/data/a','url':'https://old/root','other':'/old/root2/a'},'/old/root','/new/root')
    assert result=={'path':'/new/root/data/a','url':'https://old/root','other':'/old/root2/a'}


def test_profile_defaults_do_not_require_developer_home(tmp_path):
    import os
    import subprocess
    import sys
    project=Path(__file__).resolve().parents[2]
    result=subprocess.run([sys.executable,'-c',
        'import json;from app.config import Settings,get_settings;'
        'a=Settings();b=get_settings();'
        'print(json.dumps([str(a.kalibr_workspace),str(b.perception_autoware_root),b.vision_python]))'],
        env={**{k:v for k,v in os.environ.items() if not k.startswith('APP_')},'PYTHONPATH':str(project/'backend'),'ATP_BUNDLE_ROOT':str(tmp_path),
             'APP_ENVIRONMENT':'test','APP_PERCEPTION_AUTOWARE_ROOT':str(tmp_path/'explicit-overlay')},
        check=True,capture_output=True,text=True)
    assert json.loads(result.stdout)==[str(tmp_path/'vendor/kalibr'),str(tmp_path/'explicit-overlay'),str(tmp_path/'.venv-vision/bin/python')]


def test_clean_native_environment_drops_external_overlays(monkeypatch):
    spec=importlib.util.spec_from_file_location('bundle_manage',Path(__file__).resolve().parents[2]/'deploy/bundle/manage.py')
    manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
    for key in ('AMENT_PREFIX_PATH','CMAKE_PREFIX_PATH','COLCON_PREFIX_PATH','PYTHONPATH','LD_LIBRARY_PATH'):
        monkeypatch.setenv(key,'/other/autoware/install')
    clean=manager.env_clean()
    assert not any('/other/autoware' in value for value in clean.values())
    assert clean['ENABLE_AGNOCAST']=='0'


def test_status_continues_past_damaged_state_without_claiming_success(tmp_path,monkeypatch,capsys):
    import sys
    spec=importlib.util.spec_from_file_location('bundle_manage',Path(__file__).resolve().parents[2]/'deploy/bundle/manage.py')
    manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
    monkeypatch.setattr(manager,'STATE',tmp_path)
    (tmp_path/'damaged.json').write_bytes(b'')
    (tmp_path/'finished.json').write_text(json.dumps({'status':'succeeded'}))
    (tmp_path/'interrupted.json').write_text(json.dumps({'status':'running','pid':99999999,'boot_id':'old-boot'}))
    monkeypatch.setattr(sys,'argv',['manage.py','status'])
    manager.main()
    printed=capsys.readouterr().out
    assert 'damaged unknown: unreadable state' in printed
    assert 'finished succeeded' in printed
    assert 'interrupted interrupted' in printed
    assert (tmp_path/'damaged.json').read_bytes()==b''
    assert json.loads((tmp_path/'interrupted.json').read_text())['status']=='interrupted'


def test_pinned_jetson_wheels_reject_changed_cache_and_support_offline(tmp_path):
    spec=importlib.util.spec_from_file_location('bundle_wheels',Path(__file__).resolve().parents[2]/'deploy/bundle/fetch_jetson_wheels.py')
    wheels=importlib.util.module_from_spec(spec);spec.loader.exec_module(wheels)
    item={'name':'fixture.whl','sha256':hashlib.sha256(b'valid').hexdigest(),'url':'https://invalid.example/fixture.whl'}
    with pytest.raises(FileNotFoundError):wheels.fetch(item,tmp_path,offline=True)
    (tmp_path/'fixture.whl').write_bytes(b'valid')
    assert wheels.fetch(item,tmp_path,offline=True)==tmp_path/'fixture.whl'
    (tmp_path/'fixture.whl').write_bytes(b'changed')
    with pytest.raises(ValueError,match='hash mismatch'):wheels.fetch(item,tmp_path,offline=True)


def test_source_release_launcher_runs_after_extraction(tmp_path):
    import subprocess
    spec=importlib.util.spec_from_file_location('bundle_release',Path(__file__).resolve().parents[2]/'deploy/bundle/release.py')
    release=importlib.util.module_from_spec(spec);spec.loader.exec_module(release)
    source=tmp_path/'source';source.mkdir()
    (source/'bundle.json').write_text(json.dumps({'version':'fixture'}))
    launcher=source/'manage.sh';launcher.write_text('#!/bin/sh\nprintf "relocated-ok\\n"\n');launcher.chmod(0o644)
    target=tmp_path/'source.tar.gz'
    with pytest.raises(ValueError,match='executable'):release.seal(source,target)
    assert not target.exists()
    launcher.chmod(0o755)
    binary=source/'windows-helper.exe';binary.write_bytes(b'MZ'+b'\0'*128)
    with pytest.raises(ValueError,match='Compiled artifact'):release.seal(source,target)
    binary.unlink()
    import sqlite3
    database=source/'records.db'
    with sqlite3.connect(database) as connection:connection.execute('create table accounts (id integer)')
    with pytest.raises(ValueError,match='Database'):release.seal(source,target)
    database.unlink()
    (source/'kernel.db').write_text('// oneDNN code-generation source\n')
    release.seal(source,target)
    unpacked=tmp_path/'different-prefix'
    with tarfile.open(target) as tar:tar.extractall(unpacked)
    result=subprocess.run([str(unpacked/'teaching-platform/manage.sh')],check=True,capture_output=True,text=True)
    assert result.stdout=='relocated-ok\n'
    manifest=json.loads((unpacked/'teaching-platform/SOURCE-MANIFEST.json').read_text())
    assert manifest['files']['manage.sh']['mode']==0o755
    assert (unpacked/'teaching-platform/kernel.db').read_text().startswith('// oneDNN')


def test_framework_collection_keeps_codegen_sources_but_excludes_binaries(tmp_path):
    import sqlite3
    spec=importlib.util.spec_from_file_location('bundle_collect',Path(__file__).resolve().parents[2]/'deploy/bundle/collect.py')
    collector=importlib.util.module_from_spec(spec);spec.loader.exec_module(collector)
    source=tmp_path/'upstream';source.mkdir()
    (source/'kernel.db').write_text('// kernel generator input\n')
    (source/'cmake-build-fix.patch').write_text('source patch\n')
    (source/'cmake-build-release').mkdir()
    (source/'cmake-build-release/cache').write_text('generated')
    (source/'windows.exe').write_bytes(b'MZ'+b'\0'*128)
    with sqlite3.connect(source/'private.db') as db:db.execute('create table accounts (id integer)')
    target=tmp_path/'bundled'
    collector.copy_source(source,target,framework=True)
    assert {p.name for p in target.iterdir()}=={'kernel.db','cmake-build-fix.patch'}


def test_resumed_build_discards_only_interrupted_objects(tmp_path,monkeypatch):
    from types import SimpleNamespace
    spec=importlib.util.spec_from_file_location('bundle_manage',Path(__file__).resolve().parents[2]/'deploy/bundle/manage.py')
    manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
    monkeypatch.setattr(manager,'ROOT',tmp_path);monkeypatch.setattr(manager,'STATE',tmp_path/'state')
    package=tmp_path/'workspace/build/example';package.mkdir(parents=True)
    (package/'empty.o').write_bytes(b'');(package/'empty.o.d').write_bytes(b'')
    (package/'unfinished.o').write_bytes(b'object');(package/'unfinished.o.d').write_bytes(b'')
    (package/'valid.o').write_bytes(b'object');(package/'valid.o.d').write_bytes(b'dependencies')
    monkeypatch.setattr(manager,'shell',lambda *a,**k:None)
    # The fixture checks recovery without requiring a ROS installation on CI.
    exists=Path.is_file
    monkeypatch.setattr(Path,'is_file',lambda p:True if str(p)=='/opt/ros/humble/setup.bash' else exists(p))
    manager.ros_build('fixture','workspace',SimpleNamespace(jobs=2),[])
    assert {p.name for p in package.iterdir()}=={'valid.o','valid.o.d'}
    assert len(json.loads((tmp_path/'state/fixture-recovered-generated-files.json').read_text())['removed_empty_objects'])==2


def test_orin_fusion_profile_rejects_wrong_architecture_cuda_and_version_pair(tmp_path):
    import ast
    import shutil
    import subprocess
    project=Path(__file__).resolve().parents[2]
    source=project/'backend/app/fusion_runtime.py'
    # The development X86 source keeps its existing grading fingerprint. Only
    # the exported Orin source receives the declared deployment patch.
    if 'def validate_vision_identity(' not in source.read_text():
        target=tmp_path/'backend/app';target.mkdir(parents=True)
        for name in ['backend/app/fusion_runtime.py','backend/app/fusion_yolo.py','scripts/publish_exp08_reference.py','configs/exp08.yaml','backend/app/rules/exp08.yaml']:
            destination=tmp_path/name;destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(project/name,destination)
        subprocess.run(['patch','-p1','--batch','--forward','-i',str(project/'deploy/bundle/patches/fusion-orin-vision-profile.patch')],cwd=tmp_path,check=True,capture_output=True)
        source=target/'fusion_runtime.py'
    function=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='validate_vision_identity')
    namespace={}
    exec(compile(ast.Module(body=[function],type_ignores=[]),str(source),'exec'),namespace)
    validate=namespace['validate_vision_identity']
    identity={'torch':'2.8.0','torchvision':'0.23.0','ultralytics':'8.4.146','cuda':'12.6','architecture':'aarch64'}
    validate(identity)
    validate({**identity,'torch':'2.7.1','torchvision':'0.22.1'})
    for key,value in [('torch','2.9.0'),('torchvision','0.22.1'),('cuda',None),('cuda','12.8'),('architecture','x86_64'),('ultralytics','8.4.147')]:
        with pytest.raises(ValueError):validate({**identity,key:value})
    function=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='validate_reference_identity')
    exec(compile(ast.Module(body=[function],type_ignores=[]),str(source),'exec'),namespace)
    check=namespace['validate_reference_identity']
    current={'yolo':identity,'centerpoint':{'gpu':'Orin','tensorrt':'10.3'},'adapter_sha256':'a','source_manifest_sha256':'b','runtime_sha256':'c'}
    check(current,{'runtime_identity':current})
    check(current,None)
    with pytest.raises(ValueError):check(current,{'course_version':'legacy-unfrozen'})
    # Two individually allowed dependency pairs cannot share a frozen grade.
    changed={**current,'yolo':{**identity,'torch':'2.7.1','torchvision':'0.22.1'}}
    with pytest.raises(ValueError):check(changed,{'runtime_identity':current})
    with pytest.raises(ValueError):check({**current,'centerpoint':{'gpu':'another GPU','tensorrt':'10.3'}},{'runtime_identity':current})
