#!/usr/bin/env python3
"""Create a source-only release, with the complete enabled ROS dependency closure.

Runs on the development machine. Never copies an install tree or student data.
External locations are explicit build inputs, recorded as provenance, not runtime paths.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
IGNORED = {'.git', '.codex', '.agents', '.cache', '.ccache', '.uv-cache', '__pycache__',
           'node_modules', 'build', 'install', 'log', 'dist', 'devel', 'native_build',
           'ros2_build', 'ros2_install', 'ros2_log', '.pytest_cache', 'outputs', 'output'}
SUFFIXES = {'.pyc', '.o', '.a', '.so', '.dll', '.exe', '.dylib', '.engine', '.pt', '.pth', '.onnx', '.deb', '.zip', '.bag', '.db3', '.db', '.sqlite', '.sqlite3'}

def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1024*1024), b''): h.update(b)
    return h.hexdigest()

def copy_source(source, target, root_excludes=(), framework=False):
    source = source.resolve()
    # Framework repositories contain source directories named build/install.
    # Exclude their generated top-level builds, never similarly named sources.
    ignored = IGNORED - {'build', 'install', 'log', 'dist', 'outputs', 'output'} if framework else IGNORED
    # oneDNN's .db files are text code-generation inputs, not account databases.
    suffixes = SUFFIXES - {'.db'} if framework else SUFFIXES
    def ignore(directory, names):
        skip={n for n in names if n in ignored or (n.startswith(('.venv','cmake-build-')) and (Path(directory)/n).is_dir())
                or n in {'CMakeFiles','CMakeCache.txt','.ninja_log','.ninja_deps','.DS_Store'} or n.endswith('.egg-info') or n == '.env'
                or Path(n).suffix in suffixes or '.so.' in n or n.endswith(('.tar.gz', '.tar.xz'))
                or (Path(directory)==source and n in root_excludes)}
        for n in set(names)-skip:
            p=Path(directory)/n
            if p.is_file():
                with p.open('rb') as f:
                    header=f.read(16)
                    if header.startswith((b'\x7fELF', b'SQLite format 3\x00')):skip.add(n)
        return skip
    for directory, dirs, files in os.walk(source):
        dirs[:] = [d for d in dirs if d not in ignore(directory, dirs)]
        for n in dirs + files:
            p = Path(directory)/n
            if n not in ignore(directory, [n]) and p.is_symlink() and not p.resolve().is_relative_to(source):
                raise ValueError(f'External source symlink: {p}')
    shutil.copytree(source, target, ignore=ignore, dirs_exist_ok=True, symlinks=True)
    for p in target.rglob('*'):
        if p.is_symlink():
            original=source/p.relative_to(target)
            resolved=target/original.resolve().relative_to(source)
            p.unlink();p.symlink_to(os.path.relpath(resolved,p.parent))
            continue
        if p.is_file():
            with p.open('rb') as f:
                if f.read(4) == b'\x7fELF':
                    raise ValueError(f'Compiled binary in source tree: {p}')

def source_record(path, dest):
    def git(*args):
        r = subprocess.run(['git','-C',str(path),*args], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    patch = git('diff', '--binary', 'HEAD', '--', '.')
    return {'source':str(path), 'destination':dest, 'revision':git('rev-parse','HEAD'),
            'origin':git('remote','get-url','origin'), 'local_patch':patch,
            'submodules':git('submodule','status','--recursive'),
            'licenses':[str(p.relative_to(path)) for p in path.rglob('*')
                        if p.is_file() and p.name.upper().startswith(('LICENSE','COPYING'))
                        and not set(p.relative_to(path).parts) & IGNORED]}


def copy_repository_licenses(path, dest, name):
    result = subprocess.run(['git','-C',str(path),'rev-parse','--show-toplevel'],capture_output=True,text=True)
    repo = Path(result.stdout.strip()) if result.returncode == 0 else path
    names = []
    for file in repo.iterdir():
        if file.is_file() and file.name.upper().startswith(('LICENSE','COPYING','NOTICE','COPYRIGHT')):
            target=dest/'licenses'/name/file.name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(file,target);names.append(str(target.relative_to(dest)))
    return names

def ros_closure(roots, seeds):
    from catkin_pkg.package import parse_package
    index = {}
    ctx = {'ROS_VERSION':'2','ROS_DISTRO':'humble','ROS_PYTHON_VERSION':'3','ENABLE_AGNOCAST':'0'}
    for root in roots:
        for directory, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in IGNORED and not d.startswith('.')]
            if 'package.xml' in files:
                p = Path(directory)
                try:
                    package = parse_package(str(p), warnings=[])
                    package.evaluate_conditions(ctx)
                except Exception as e:
                    raise ValueError(f'Cannot parse {p}: {e}') from e
                index[package.name] = (p, package)
    found, external, pending = {}, set(), list(seeds)
    while pending:
        name = pending.pop()
        if name in found: continue
        if name not in index:
            external.add(name); continue
        path, package = index[name]; found[name] = path
        for field in ('build_depends','buildtool_depends','build_export_depends',
                      'buildtool_export_depends','exec_depends'):
            pending.extend(d.name for d in getattr(package,field) if d.evaluated_condition is not False)
    return found, sorted(external)

def collect(args):
    dest = args.output.resolve()
    if dest.exists(): raise ValueError('Output must be a new directory; existing releases are immutable')
    dest.mkdir(parents=True)
    records=[]
    for name in ['backend','frontend','configs','deploy','scripts','tests']:
        copy_source(ROOT/name, dest/name, {'tmp', 'test-results', 'playwright-report'} if name == 'frontend' else ())
    for name in ['README.md','AGENTS.md','manage.sh']:
        shutil.copy2(ROOT/name, dest/name)
    copy_source(ROOT/'vendor/camera_hub', dest/'vendor/camera_hub')
    records.append({'source':'owner-supplied Jetson native Hub snapshot', 'destination':'vendor/camera_hub', 'provenance':'vendor/camera_hub/TEACHING_PROVENANCE.json'})
    copy_source(ROOT/'vendor/meteor',dest/'vendor/meteor',{'models','data','out','var'})
    records.append({'source':'owner-supplied METEOR source snapshot','destination':'vendor/meteor',
                    'provenance':'vendor/meteor/SOURCE_MANIFEST.json','runtime_assets':'installed separately by manage.sh meteor install-materials'})
    for driver in ['nav680_ros2','robosense_lidar']:
        if (ROOT/'vendor'/driver).is_dir():
            copy_source(ROOT/'vendor'/driver, dest/'vendor'/driver)
            records.append({'source':'owner-supplied teaching driver snapshot','destination':'vendor/'+driver})
    for name in ['ros2_ws','perception_ws','fusion_ws']:
        copy_source(ROOT/name/'src',dest/name/'src')
    # The fusion runtime verifies this source identity before accepting jobs.
    # It is deliberately outside src and is not generated by colcon.
    shutil.copy2(ROOT/'fusion_ws/sources.json',dest/'fusion_ws/sources.json')
    for name in ['docs']:
        copy_source(ROOT/name, dest/name)
    profile_patch='deploy/bundle/patches/fusion-orin-vision-profile.patch'
    subprocess.run(['patch','-p1','--batch','--forward','-i',str(dest/profile_patch)],cwd=dest,check=True)
    pkgs, external = ros_closure([args.autoware/'src', ROOT/'perception_ws/src', ROOT/'fusion_ws/src'],
       {'teaching_multi_object_tracker','teaching_fusion_adapter','teaching_perception_adapter',
        'autoware_lidar_centerpoint','autoware_ground_segmentation','autoware_pointcloud_preprocessor'})
    own = {'teaching_multi_object_tracker','teaching_fusion_adapter','teaching_perception_adapter','autoware_lidar_centerpoint'}
    for name,path in sorted(pkgs.items()):
        if name in own: continue
        rel = 'vendor_ros_ws/src/'+name
        copy_source(path,dest/rel); record=source_record(path,rel)
        record['repository_licenses']=copy_repository_licenses(path,dest,name)
        records.append(record)
    for name,path in [('kalibr',args.kalibr),('fast_calib',args.fast_calib),('ufld',args.ufld)]:
        rel='vendor/'+name
        copy_source(path,dest/rel,{'data','calib_data','models','cam.bin','test1.bin','test2.bin','calib_result.yaml'})
        record=source_record(path,rel);record['repository_licenses']=copy_repository_licenses(path,dest,name)
        if name=='fast_calib':record['opencv_compatibility_patch']='deploy/bundle/patches/fast-calib-opencv-api.patch'
        if name=='kalibr':record['imucam_relocation_patch']='deploy/bundle/patches/kalibr-imucam-relocation.patch'
        records.append(record)
    launcher=dest/'vendor/kalibr/scripts/start_kalibr_teaching.sh'
    before=launcher.read_text()
    after=before.replace('${KALIBR_WS:-/home/wk/wk/cali_tools/kalibr-master}',
                         '${KALIBR_WS:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}')
    if before!=after:
        import difflib
        launcher.write_text(after)
        patch=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='a/scripts/start_kalibr_teaching.sh',tofile='b/scripts/start_kalibr_teaching.sh'))
        next(r for r in records if r['destination']=='vendor/kalibr')['bundle_patch']=patch
    desktop_patch=dest/'deploy/bundle/patches/desktop-bundle-environment.patch'
    subprocess.run(['patch','-p1','--batch','--forward','-i',str(desktop_patch)],cwd=dest,check=True)
    ufld_patch='deploy/bundle/patches/ufld-orin-builder.patch'
    subprocess.run(['patch','-p1','--batch','--forward','-i',str(dest/ufld_patch)],cwd=dest,check=True)
    next(r for r in records if r['destination']=='vendor/ufld')['orin_builder_patch']=ufld_patch
    for record in records:
        if record['destination'] in {'vendor/kalibr','vendor/fast_calib'}:
            record['desktop_environment_patch']='deploy/bundle/patches/desktop-bundle-environment.patch'
    for name,path in [('pytorch',args.pytorch),('vision',args.torchvision),('ultralytics',args.ultralytics)]:
        if path is None:
            raise ValueError(f'{name} source is required for an independent native bundle')
        rel='vendor/'+name
        copy_source(path,dest/rel,{'build','dist','install','runs','datasets'},framework=True)
        record=source_record(path,rel)
        record['repository_licenses']=copy_repository_licenses(path,dest,name)
        records.append(record)
    # FAST-Calib only uses Livox message types offline. Bundle the unmodified
    # messages and license, without requiring an unrelated hardware SDK/driver.
    livox = dest/'vendor_ros_ws/src/livox_ros_driver2'; livox.mkdir(parents=True)
    copy_source(args.livox/'msg',livox/'msg')
    licenses=[p for p in args.livox.iterdir() if p.is_file() and p.name.upper().startswith('LICENSE')]
    if not licenses:raise ValueError('Livox source license is missing')
    shutil.copy2(licenses[0],livox/licenses[0].name)
    (livox/'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.8)
project(livox_ros_driver2)
find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(std_msgs REQUIRED)
rosidl_generate_interfaces(${PROJECT_NAME} "msg/CustomPoint.msg" "msg/CustomMsg.msg" DEPENDENCIES std_msgs)
ament_export_dependencies(rosidl_default_runtime)
ament_package()
''')
    (livox/'package.xml').write_text('''<package format="3"><name>livox_ros_driver2</name><version>1.2.4</version><description>Original Livox messages for offline teaching; no hardware driver.</description><maintainer email="teaching@example.org">Teaching Platform</maintainer><license>MIT</license><buildtool_depend>ament_cmake</buildtool_depend><build_depend>rosidl_default_generators</build_depend><exec_depend>rosidl_default_runtime</exec_depend><depend>std_msgs</depend><member_of_group>rosidl_interface_packages</member_of_group><export><build_type>ament_cmake</build_type></export></package>''')
    record=source_record(args.livox,'vendor_ros_ws/src/livox_ros_driver2')
    record['repository_licenses']=copy_repository_licenses(args.livox,dest,'livox_ros_driver2')
    records.append(record)
    (dest/'bundle.json').write_text(json.dumps({'version':args.version,'profile':'orin-jp621','platform_patches':[profile_patch],
        'source_only':True,'experiments':[f'EXP{i:02}' for i in range(1,9)]+['EXP10'],
        'external_rosdep_keys':external,'sources':records},ensure_ascii=False,indent=2))
    (dest/'manage.sh').chmod(0o755)
    print(json.dumps({'output':str(dest),'ros_packages':len(pkgs),'external_keys':external}))

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True);p.add_argument('--version',default='2026.10-orin-v1')
    p.add_argument('--autoware',type=Path,required=True);p.add_argument('--kalibr',type=Path,required=True)
    p.add_argument('--fast-calib',type=Path,required=True);p.add_argument('--ufld',type=Path,required=True)
    p.add_argument('--livox',type=Path,required=True)
    p.add_argument('--pytorch',type=Path,required=True)
    p.add_argument('--torchvision',type=Path,required=True)
    p.add_argument('--ultralytics',type=Path,required=True)
    collect(p.parse_args())

if __name__=='__main__': main()
