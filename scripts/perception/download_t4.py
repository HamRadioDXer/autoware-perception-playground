"""Bounded parallel HTTP ranges feeding a streaming tar reader.
Retains only point clouds/annotation JSON. No archive or camera images on disk.
Interrupted downloads may be rerun: existing complete source files are reused.
"""

import argparse, concurrent.futures, io, json, pathlib, shutil, tarfile, time, urllib.request

URL = "https://autoware-files.s3.us-west-2.amazonaws.com/dataset/lidar_detection_sample_dataset.tar.gz"
p = argparse.ArgumentParser()
p.add_argument("--output", type=pathlib.Path, required=True)
p.add_argument("--connections", type=int, default=6)
a = p.parse_args()
a.output.mkdir(parents=True, exist_ok=True)
progress = {
    "status": "RUNNING",
    "download_bytes": 0,
    "retained_files": 0,
    "retained_bytes": 0,
}


def record():
    (a.output.parent / "download.json").write_text(json.dumps(progress))
    print(progress, flush=True)


class RangeStream:
    def __init__(self):
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=a.connections)
        self.chunk = 8 * 1024**2
        self.offset = 0
        self.pending = []
        self.buffer = io.BytesIO()
        self.next = 0
        self.last = time.monotonic()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        response = opener.open(urllib.request.Request(URL, method="HEAD"), timeout=30)
        self.size = int(response.headers["Content-Length"])
        self.etag = response.headers["ETag"]
        response.close()
        for _ in range(a.connections):
            self.enqueue()

    def fetch(self, start):
        end = min(self.size - 1, start + self.chunk - 1)
        for attempt in range(30):
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(
                    urllib.request.Request(
                        URL,
                        headers={
                            "Range": f"bytes={start}-{end}",
                            "If-Match": self.etag,
                        },
                    ),
                    timeout=30,
                ) as r:
                    if r.status != 206 or r.headers.get("ETag") != self.etag:
                        raise RuntimeError("Source changed or range unsupported")
                    data = r.read(end - start + 1)
                    if len(data) != end - start + 1:
                        raise IOError("Incomplete range")
                    return data
            except Exception:
                if attempt == 29:
                    raise
                time.sleep(min(5, attempt + 1))

    def enqueue(self):
        if self.next < self.size:
            self.pending.append(self.pool.submit(self.fetch, self.next))
            self.next += self.chunk

    def read(self, n):
        out = bytearray()
        while len(out) < n:
            b = self.buffer.read(n - len(out))
            if b:
                out.extend(b)
                continue
            if not self.pending:
                break
            data = self.pending.pop(0).result()
            self.buffer = io.BytesIO(data)
            self.enqueue()
            progress["download_bytes"] += len(data)
            if time.monotonic() - self.last > 20:
                record()
                self.last = time.monotonic()
        return bytes(out)

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)


reader = RangeStream()
try:
    with tarfile.open(fileobj=reader, mode="r|gz") as archive:
        for member in archive:
            rel = pathlib.PurePosixPath(member.name)
            if ".." in rel.parts or rel.is_absolute() or not member.isfile():
                continue
            if member.name.endswith((".pcd.bin", ".json")):
                target = a.output.joinpath(*rel.parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    if shutil.disk_usage(a.output).free < member.size + 512 * 1024**2:
                        raise RuntimeError("DISK_SPACE_LOW")
                    tmp = target.with_name(target.name + ".partial")
                    with archive.extractfile(member) as src, tmp.open("wb") as dest:
                        shutil.copyfileobj(src, dest)
                    tmp.replace(target)
                progress["retained_files"] += 1
                progress["retained_bytes"] += member.size
    progress.update(status="SUCCEEDED", source_url=URL, etag=reader.etag)
    record()
except Exception as e:
    progress.update(status="FAILED", error=str(e))
    record()
    raise
finally:
    reader.close()
