#!/usr/bin/env python3
"""Seal a source staging directory into a deterministic, verified archive."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile

def hash_file(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def seal(root, archive):
    root=root.resolve()
    launcher=root/'manage.sh'
    if not launcher.is_file() or not launcher.stat().st_mode & 0o111:
        raise ValueError('manage.sh must be executable before sealing the source release')
    forbidden={'.git','.env','node_modules','__pycache__'}
    if any((root/p).exists() for p in ('var','data/platform.db','.venv','frontend/dist')):
        raise ValueError('Deployment state must not enter a source archive')
    files={};links={}
    for directory,dirs,names in os.walk(root,followlinks=False):
        for n in list(dirs):
            if n in forbidden or n in {'CMakeFiles'} or n.startswith(('.venv','cmake-build-')) or n.endswith('.egg-info'):
                raise ValueError('Runtime/cache directory in source release: '+str(Path(directory)/n))
        for name in [*names,*[n for n in dirs if (Path(directory)/n).is_symlink()]]:
            p=Path(directory)/name;rel=str(p.relative_to(root))
            if name in forbidden or name=='CMakeCache.txt':raise ValueError('Forbidden release file: '+rel)
            if p.is_symlink():
                if not p.resolve().is_relative_to(root):raise ValueError('External release symlink: '+rel)
                links[rel]=os.readlink(p);continue
            if p.suffix in {'.pyc','.engine','.o','.so','.a','.dll','.exe','.dylib'} or '.so.' in p.name:raise ValueError('Compiled artifact: '+rel)
            with p.open('rb') as f:
                header=f.read(16)
                if header.startswith(b'\x7fELF'):raise ValueError('Native binary: '+rel)
                if header.startswith(b'SQLite format 3\x00'):raise ValueError('Database in source release: '+rel)
            files[rel]={'sha256':hash_file(p),'bytes':p.stat().st_size,
                        'mode':0o755 if p.stat().st_mode & 0o111 else 0o644}
    manifest={'format':1,'kind':'source','version':json.loads((root/'bundle.json').read_text())['version'],
              'files':files,'symlinks':links}
    archive.parent.mkdir(parents=True,exist_ok=True)
    if archive.exists():raise ValueError('Do not overwrite a sealed release')
    partial=archive.with_suffix(archive.suffix+'.partial')
    with partial.open('wb') as raw,gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0,compresslevel=3) as z,tarfile.open(fileobj=z,mode='w|') as tar:
        for rel in sorted(set(files)|set(links)):
            p=root/rel;info=tar.gettarinfo(str(p),arcname='teaching-platform/'+rel)
            info.uid=info.gid=0;info.uname=info.gname='';info.mtime=0
            info.mode=0o755 if p.stat().st_mode&0o111 else 0o644
            if p.is_symlink():tar.addfile(info)
            else:
                with p.open('rb') as f:tar.addfile(info,f)
        encoded=json.dumps(manifest,ensure_ascii=False,sort_keys=True).encode()
        info=tarfile.TarInfo('teaching-platform/SOURCE-MANIFEST.json');info.size=len(encoded);info.mode=0o644
        tar.addfile(info,io.BytesIO(encoded))
    partial.rename(archive)
    archive.with_suffix(archive.suffix+'.sha256').write_text(hash_file(archive)+'  '+archive.name+'\n')
    print(json.dumps({'archive':str(archive),'files':len(files),'bytes':archive.stat().st_size}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('archive',type=Path)
    a=p.parse_args();seal(a.root,a.archive)
