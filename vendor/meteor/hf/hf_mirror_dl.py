#!/usr/bin/env python3
"""Download files from a HuggingFace repo through hf-mirror.com (stdlib only).
usage: hf_mirror_dl.py <models|datasets> <repo> <local_dir> [path_prefix ...]"""
import json, os, subprocess, sys, urllib.error, urllib.request
EP = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com")
kind, repo, out = sys.argv[1], sys.argv[2], sys.argv[3]
prefixes = sys.argv[4:] or [""]

def tree(path):
    url = f"{EP}/api/{kind}/{repo}/tree/main/{path}".rstrip("/")
    try:
        items = json.load(urllib.request.urlopen(url, timeout=60))
    except urllib.error.HTTPError as e:   # a single file, not a directory
        if e.code != 404 or not path:
            raise
        yield path, -1
        return
    for f in items:
        if f["type"] == "directory":
            yield from tree(f["path"])
        else:
            yield f["path"], f.get("size", 0)

base = f"{EP}/{'datasets/' if kind == 'datasets' else ''}{repo}/resolve/main"
jobs = int(os.environ.get("HF_JOBS", "16"))


def fetch(item):
    p, sz = item
    dst = os.path.join(out, p)
    if os.path.isfile(dst) and (sz < 0 or os.path.getsize(dst) == sz):
        return None
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    r = subprocess.run(["curl", "-sSfL", "--retry", "5", "-C", "-", "-o", dst, f"{base}/{p}"])
    return ("OK  " if r.returncode == 0 else "ERR ") + p


from concurrent.futures import ThreadPoolExecutor
for pre in prefixes:
    items = list(tree(pre))
    print(f"{pre or '/'}: {len(items)} files", flush=True)
    with ThreadPoolExecutor(jobs) as ex:
        for msg in ex.map(fetch, items):
            if msg and not msg.startswith("OK"):
                print(msg, flush=True)
print("DONE", prefixes, flush=True)
