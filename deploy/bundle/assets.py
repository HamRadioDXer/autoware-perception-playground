#!/usr/bin/env python3
"""Versioned assets, verified extraction and installation-time path relocation."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parents[2]

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def create(kind, archive, platform, kalibr_bag, fast, ufld, centerpoint, yolo):
    entries={}
    def add(source, dest):
        if not source.exists():raise FileNotFoundError(source)
        files=source.rglob('*') if source.is_dir() else [source]
        for p in sorted(files):
            if p.is_symlink():raise ValueError(f'Asset symlink: {p}')
            if p.is_file():
                rel=str(PurePosixPath(dest)/(p.relative_to(source) if source.is_dir() else ''))
                if rel in entries:raise ValueError('Duplicate asset: '+rel)
                entries[rel]=p
    if kind=='models':
        for p in sorted(centerpoint.iterdir()):
            if p.suffix in {'.onnx','.yaml'}:add(p,'models/centerpoint/'+p.name)
        add(yolo/'yolo26n.pt','models/yolo/yolo26n.pt')
        for name in ['culane_res18.onnx','culane_res18.pth']:add(ufld/'models'/name,'vendor/ufld/models/'+name)
    else:
        for part in ['perception/preset/clouds','perception/preset/source','perception/preset/manifest.json',
                     'perception/exp03/manifest.json','perception/exp03/standards','perception/exp03/standards.json',
                     'perception/fusion/preset/training','perception/fusion/preset/manifest.json','perception/fusion/preset/truth.json',
                     'vision-course/gtsdb/gtsdb-teaching.zip','vision-course/gtsdb/manifest.json',
                     'vision-course/gtsdb/SOURCE_README.txt','vision-course/gtsdb/source-gt.txt']:
            add(platform/'data'/part,'data/'+part)
        add(kalibr_bag,'data/course/exp04/rosbag2_curated')
        add(fast/'config/camera4','data/course/exp05/camera4')
        add(Path('/home/wk/Downloads/calib_image44444.png'),'data/course/exp05/camera4.png')
        add(ufld/'data','vendor/ufld/data')
    manifest={'format':1,'version':'2026.10-orin-v1','kind':kind,
              'source_platform_root':str(platform.resolve()),'files':{}}
    archive.parent.mkdir(parents=True,exist_ok=True)
    if archive.exists():raise ValueError('Archive already exists')
    temporary=archive.with_suffix(archive.suffix+'.partial')
    with tarfile.open(temporary,'w:gz',compresslevel=1) as tar:
        for i,(name,p) in enumerate(sorted(entries.items())):
            manifest['files'][name]={'sha256':sha(p),'bytes':p.stat().st_size}
            info=tar.gettarinfo(str(p),arcname=name);info.uid=info.gid=0;info.uname=info.gname='';info.mtime=0;info.mode=0o644
            with p.open('rb') as f:tar.addfile(info,f)
            if i%100==0:print(f'{kind}: {i}/{len(entries)}',flush=True)
        raw=json.dumps(manifest,ensure_ascii=False,sort_keys=True).encode()
        info=tarfile.TarInfo('ASSET-MANIFEST.json');info.size=len(raw);info.mode=0o644;tar.addfile(info,io.BytesIO(raw))
    temporary.rename(archive)
    archive.with_suffix(archive.suffix+'.sha256').write_text(sha(archive)+'  '+archive.name+'\n')
    print(json.dumps({'archive':str(archive),'files':len(entries),'bytes':archive.stat().st_size}))

def relocate(value, old, new):
    if isinstance(value,dict):return {relocate(k,old,new):relocate(v,old,new) for k,v in value.items()}
    if isinstance(value,list):return [relocate(v,old,new) for v in value]
    if isinstance(value,str) and (value==old or value.startswith(old+'/')):return new+value[len(old):]
    return value

def install(archive, root):
    root=root.resolve();(root/'var').mkdir(parents=True,exist_ok=True)
    sidecar=archive.with_suffix(archive.suffix+'.sha256')
    if sidecar.exists() and sha(archive)!=sidecar.read_text().split()[0]:
        raise ValueError('Archive SHA256 mismatch')
    staging=Path(tempfile.mkdtemp(prefix='assets-',dir=root/'var'))
    try:
        with tarfile.open(archive,'r:gz') as tar:
            members=tar.getmembers();names=[m.name for m in members]
            if len(names)!=len(set(names)):raise ValueError('Duplicate archive entries')
            manifest=json.load(tar.extractfile('ASSET-MANIFEST.json'))
            if manifest.get('format')!=1 or manifest.get('kind') not in {'models','course'}:raise ValueError('Unknown asset format')
            if set(names)!={'ASSET-MANIFEST.json',*manifest['files']}:raise ValueError('Unlisted archive files')
            required=sum(m.size for m in members)+512*1024**2
            if shutil.disk_usage(root).free<required:raise RuntimeError('Insufficient disk space for verified asset staging')
            for index,member in enumerate(members):
                if member.name=='ASSET-MANIFEST.json':continue
                name=PurePosixPath(member.name)
                allowed=(str(name).startswith(('models/','vendor/ufld/models/')) if manifest['kind']=='models'
                         else str(name).startswith(('data/perception/','data/vision-course/','data/course/','vendor/ufld/data/')))
                if not member.isfile() or name.is_absolute() or '..' in name.parts or not allowed:raise ValueError('Unsafe asset path')
                expected=manifest['files'][member.name]
                if member.size!=expected['bytes']:raise ValueError('Asset size mismatch')
                dest=staging/member.name;dest.parent.mkdir(parents=True,exist_ok=True)
                with tar.extractfile(member) as src,dest.open('wb') as out:shutil.copyfileobj(src,out,1024*1024)
                if sha(dest)!=expected['sha256']:raise ValueError('Asset hash mismatch: '+member.name)
                if index%100==0:print(f"{manifest['kind']}: verified {index + 1}/{len(members)}",flush=True)
        old=manifest['source_platform_root']
        for p in staging.rglob('*.json'):
            data=json.loads(p.read_text());rebased=relocate(data,old,str(root))
            if rebased!=data:p.write_text(json.dumps(rebased,ensure_ascii=False,sort_keys=True))
        for p in staging.rglob('*'):
            if not p.is_file():continue
            dest=root/p.relative_to(staging)
            if not dest.resolve().is_relative_to(root):raise ValueError('Existing path escapes installation root')
            if dest.exists() and sha(dest)!=sha(p):raise ValueError('Existing different asset; use a new deployment: '+str(dest))
        for p in staging.rglob('*'):
            if p.is_file():
                dest=root/p.relative_to(staging);dest.parent.mkdir(parents=True,exist_ok=True);p.replace(dest)
        receipts=root/'var/deployment';receipts.mkdir(parents=True,exist_ok=True)
        (receipts/(manifest['kind']+'-assets.json')).write_text(json.dumps({'status':'succeeded','archive_sha256':sha(archive),'manifest':manifest},ensure_ascii=False,indent=2))
        print(manifest['kind']+' assets verified and installed')
    finally:shutil.rmtree(staging)

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('install');q.add_argument('archive',type=Path);q.add_argument('--root',type=Path,default=ROOT)
    q=sub.add_parser('create');q.add_argument('kind',choices=['models','course']);q.add_argument('--output',type=Path,required=True)
    q.add_argument('--platform',type=Path,default=ROOT);q.add_argument('--kalibr-bag',type=Path,default=Path('/home/wk/123/rosbag2_curated'))
    q.add_argument('--fast',type=Path,default=Path('/home/wk/wk/cali_tools/fast_cali2_tool/FAST-Calib2-main'))
    q.add_argument('--ufld',type=Path,default=Path('/home/wk/wk/ufld_v2'))
    q.add_argument('--centerpoint',type=Path,default=Path('/home/wk/autoware_data/lidar_centerpoint'))
    q.add_argument('--yolo',type=Path,default=Path('/home/wk/wk/yolo26/weights/ultralytics'))
    a=p.parse_args()
    if a.command=='install':install(a.archive,a.root)
    else:create(a.kind,a.output,a.platform,a.kalibr_bag,a.fast,a.ufld,a.centerpoint,a.yolo)

if __name__=='__main__':main()
