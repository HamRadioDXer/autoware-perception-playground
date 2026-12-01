#!/usr/bin/env python3
"""Audit native outputs in the currently sourced, clean bundle environment."""
import json
import os
from pathlib import Path
import platform
import struct
import subprocess

ROOT=Path(__file__).resolve().parents[2]


def audit():
    failures=[];objects=[];caches=[]
    forbidden=('/home/wk/', '/home/jetson/autoware/', '/opt/autoware/')
    workspaces=[ROOT/p for p in ('vendor_ros_ws','ros2_ws','perception_ws','fusion_ws','vendor/kalibr','vendor/fast_calib','vendor/ufld')]
    expected=183 if platform.machine()=='aarch64' else 62
    for workspace in workspaces:
        for cache in workspace.rglob('CMakeCache.txt'):
            bad=[line for line in cache.read_text(errors='replace').splitlines()
                 if not line.startswith(('//','#')) and any(x in line for x in forbidden)]
            caches.append(str(cache))
            if bad:failures.append({'cache':str(cache),'external_paths':bad})
        install=workspace/('native_build' if workspace.name=='ufld' else 'install')
        if not install.exists():
            failures.append({'workspace':str(workspace),'error':'missing built output'});continue
        for directory,dirs,names in os.walk(install):
            # UFLD uses a native CMake build tree. Compiler probes include CUDA
            # device ELF/cubin files; these are not host runtime executables.
            dirs[:]=[name for name in dirs if name not in {'CMakeFiles','Testing'}]
            for name in names:
                path=Path(directory)/name
                if not path.is_file():continue
                with path.open('rb') as f:header=f.read(20)
                if not header.startswith(b'\x7fELF'):continue
                machine=struct.unpack('<H' if header[5]==1 else '>H',header[18:20])[0]
                result=subprocess.run(['ldd',str(path)],text=True,capture_output=True)
                output=result.stdout+result.stderr
                record={'path':str(path),'machine':machine,'dependencies':output.splitlines()}
                objects.append(record)
                if machine!=expected:failures.append({'binary':str(path),'error':'wrong CPU architecture'})
                if 'not found' in output or any(x in output for x in forbidden):
                    failures.append({'binary':str(path),'error':'unresolved or external workspace dependency','detail':output})
    if not objects:failures.append({'error':'no native outputs audited'})
    report={'architecture':platform.machine(),'status':'failed' if failures else 'passed',
            'caches':caches,'objects':objects,'failures':failures}
    target=ROOT/'var/deployment/independence-report.json';target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,indent=2))
    print(json.dumps({'status':report['status'],'native_objects':len(objects),'cmake_caches':len(caches),'failures':failures},indent=2))
    return not failures


if __name__=='__main__':raise SystemExit(0 if audit() else 1)
