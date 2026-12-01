#!/usr/bin/env python3
"""Fetch ONLY the 354 selected KITTI Tracking pairs using HTTP Range ZIP reads.

No 50 GB full-archive download. Resume verifies size and CRC, extracted data is
bounded by 2 GiB, paths are generated locally, and configuration is never run.
"""
import argparse
import concurrent.futures
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import time
import urllib.request
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.fusion_geometry import calibration, oxts_poses, parse_labels
from app.calibration_runtime import write_json

BASE = "https://s3.eu-central-1.amazonaws.com/avg-kitti/"
COUNTS = {"0000": 154, "0002": 200}
LIMIT = 2 * 1024**3


class RemoteZip(io.RawIOBase):
    def __init__(self, name):
        self.url = BASE + name
        with urllib.request.urlopen(urllib.request.Request(self.url, method="HEAD"), timeout=60) as r:
            self.size, self.etag = int(r.headers["Content-Length"]), r.headers["ETag"]
        self.pos = 0

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, pos, whence=0):
        self.pos = pos + (self.pos if whence == 1 else self.size if whence == 2 else 0)
        return self.pos

    def read(self, n=-1):
        n = min(self.size-self.pos, n if n >= 0 else self.size-self.pos)
        if n <= 0: return b""
        if n > 8*1024**2: raise ValueError("拒绝整包下载；索引读取超过上限")
        data = self.range(self.pos, n)
        self.pos += n
        return data

    def range(self, offset, length):
        for attempt in range(5):
            try:
                req = urllib.request.Request(self.url, headers={"Range": f"bytes={offset}-{offset+length-1}", "If-Match": self.etag, "Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=90) as r:
                    if r.status != 206 or not r.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                        raise ValueError("服务器没有返回指定 Range，停止下载")
                    data = r.read(length+1)
                    if len(data) != length: raise ValueError("不完整的 Range")
                    return data
            except Exception:
                if attempt == 4: raise
                time.sleep(1+attempt)

    def extract(self, info, target):
        if target.is_file():
            existing = target.read_bytes()
            if len(existing) == info.file_size and zlib.crc32(existing) & 0xffffffff == info.CRC:
                return hashlib.sha256(existing).hexdigest()
        header = self.range(info.header_offset, 30)
        fields = struct.unpack("<4s5H3I2H", header)
        if fields[0] != b"PK\x03\x04": raise ValueError("ZIP local header mismatch")
        start = info.header_offset + 30 + fields[-2] + fields[-1]
        raw = self.range(start, info.compress_size)
        data = raw if info.compress_type == zipfile.ZIP_STORED else zlib.decompress(raw, -15) if info.compress_type == zipfile.ZIP_DEFLATED else None
        if data is None or len(data) != info.file_size or zlib.crc32(data) & 0xffffffff != info.CRC:
            raise ValueError("ZIP CRC 或大小校验失败")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix+".partial")
        temporary.write_bytes(data)
        temporary.replace(target)
        return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1]/"data/perception/fusion/preset")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=True)
    hashes, origins, total = {}, [], 0
    for archive, kind, ext in [("data_tracking_calib.zip", "calib", "txt"), ("data_tracking_oxts.zip", "oxts", "txt"), ("data_tracking_label_2.zip", "label_02", "txt"), ("data_tracking_image_2.zip", "image_02", "png"), ("data_tracking_velodyne.zip", "velodyne", "bin")]:
        remote = RemoteZip(archive)
        with zipfile.ZipFile(remote) as z:
            selected = []
            for seq, count in COUNTS.items():
                names = [f"training/{kind}/{seq}.{ext}"] if ext == "txt" else [f"training/{kind}/{seq}/{i:06d}.{ext}" for i in range(count)]
                selected.extend(z.getinfo(n) for n in names)
        total += sum(i.file_size for i in selected)
        if total > LIMIT: raise ValueError("课程包超过 2 GiB 上限")
        origins.append({"url": remote.url, "etag": remote.etag, "archive_size": remote.size, "selected_files": len(selected)})
        print(f"{archive}: {len(selected)} files, cumulative {total/1024**2:.1f} MiB", flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(remote.extract, i, root/i.filename): i for i in selected}
            for n, future in enumerate(concurrent.futures.as_completed(futures), 1):
                info = futures[future]
                hashes[str(root/info.filename)] = future.result()
                if n % 25 == 0: print(f"  {n}/{len(selected)}", flush=True)
        write_json(root/"preparation.json", {"origins": origins, "file_hashes": hashes, "bytes": total})
    from PIL import Image
    import numpy as np
    frames, truths = [], {}
    for seq, count in COUNTS.items():
        cal = calibration((root/f"training/calib/{seq}.txt").read_text())
        poses = oxts_poses((root/f"training/oxts/{seq}.txt").read_text())
        labels = parse_labels((root/f"training/label_02/{seq}.txt").read_text(), cal)
        for i in range(count):
            fid = f"{seq}-{i:06d}"
            cloud, image = root/f"training/velodyne/{seq}/{i:06d}.bin", root/f"training/image_02/{seq}/{i:06d}.png"
            width, height = Image.open(image).size
            # world_from_lidar = world_from_imu * imu_from_lidar.
            world = np.asarray(poses[i]) @ np.linalg.inv(cal["lidar_from_imu"])
            frames.append({"id": fid, "scene": seq, "index": i, "timestamp_ns": (i+1)*100000000,
                "relative_time_sec": i*.1, "split": "practice" if seq == "0000" else "evaluation",
                "path": str(cloud), "sha256": hashes[str(cloud)], "image_path": str(image), "image_sha256": hashes[str(image)],
                "width": width, "height": height, "point_count": cloud.stat().st_size//16,
                "calibration": cal, "world_from_lidar": world.tolist()})
            truths[fid] = labels.get(str(i), [])
    write_json(root/"truth.json", truths)
    hashes[str(root/"truth.json")] = hashlib.sha256((root/"truth.json").read_bytes()).hexdigest()
    manifest = {"version": "kitti-tracking-0000-0002-v1", "source": "KITTI Tracking training subset", "labelled": True,
        "time_basis": "同步帧编号 × 0.1 s；不是现场延迟测量", "license": "CC BY-NC-SA 3.0; research / non-commercial education",
        "source_url": "https://www.cvlibs.net/datasets/kitti/eval_tracking.php", "origins": origins,
        "frames": frames, "truth_path": str(root/"truth.json"), "file_hashes": hashes, "bytes": total}
    write_json(root/"manifest.json", manifest)
    print(f"Ready: {len(frames)} synchronized pairs, {total/1024**2:.1f} MiB -> {root/'manifest.json'}", flush=True)


if __name__ == "__main__": main()
