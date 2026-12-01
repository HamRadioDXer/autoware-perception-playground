"""EXP03 PCD import, isolated from the frozen EXP06 algorithm runtime."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
from .calibration_runtime import Controls, write_json, sha256_file, verify_hashes


def read_pcd(path):
    """Read a bounded PCD file without accepting compressed or executable content."""
    header = {}
    with Path(path).open("rb") as stream:
        for _ in range(128):
            line = stream.readline()
            if not line:
                raise ValueError("INVALID_PCD: 缺少 DATA 头")
            try:
                text = line.decode("ascii").strip()
            except UnicodeDecodeError as exc:
                raise ValueError("INVALID_PCD: 头部必须为 ASCII") from exc
            if not text or text.startswith("#"):
                continue
            key, *values = text.split()
            header[key.upper()] = values
            if key.upper() == "DATA":
                break
        else:
            raise ValueError("INVALID_PCD: 头部过长")
        fields = header.get("FIELDS") or header.get("FIELD") or []
        sizes = [int(x) for x in header.get("SIZE", [])]
        types = header.get("TYPE", [])
        counts = [int(x) for x in header.get("COUNT", ["1"] * len(fields))]
        points_count = int((header.get("POINTS") or ["0"])[0])
        mode = (header.get("DATA") or [""])[0].lower()
        if not fields or len(fields) != len(sizes) or len(fields) != len(types) or len(fields) != len(counts):
            raise ValueError("INVALID_PCD: FIELDS/SIZE/TYPE/COUNT 不完整")
        if not {"x", "y", "z"}.issubset(fields) or any(x <= 0 for x in counts):
            raise ValueError("INVALID_PCD: 需要 x y z 字段")
        if not 0 < points_count <= 20_000_000:
            raise ValueError("INVALID_PCD: POINTS 超出范围")
        expanded = [(name, index) for name, count in zip(fields, counts) for index in range(count)]
        if mode == "ascii":
            values = np.loadtxt(stream, dtype=np.float64, ndmin=2, max_rows=points_count + 1)
            if values.shape != (points_count, len(expanded)):
                raise ValueError("INVALID_PCD: ASCII 数据数量与 POINTS 不一致")
            columns = {item: values[:, i] for i, item in enumerate(expanded)}
        elif mode == "binary":
            type_map = {
                ("F", 4): "<f4", ("F", 8): "<f8",
                ("I", 1): "i1", ("I", 2): "<i2", ("I", 4): "<i4", ("I", 8): "<i8",
                ("U", 1): "u1", ("U", 2): "<u2", ("U", 4): "<u4", ("U", 8): "<u8",
            }
            description = []
            for name, size, kind, count in zip(fields, sizes, types, counts):
                dtype = type_map.get((kind.upper(), size))
                if not dtype:
                    raise ValueError("UNSUPPORTED_PCD_FIELD: 不支持的 TYPE/SIZE")
                description.append((name, dtype, (count,)) if count > 1 else (name, dtype))
            dtype = np.dtype(description)
            raw = stream.read(points_count * dtype.itemsize + 1)
            if len(raw) != points_count * dtype.itemsize:
                raise ValueError("INVALID_PCD: binary 数据长度与 POINTS 不一致")
            records = np.frombuffer(raw, dtype=dtype, count=points_count)
            columns = {(name, i): records[name][:, i] if count > 1 else records[name]
                       for name, count in zip(fields, counts) for i in range(count)}
        elif mode == "binary_compressed":
            raise ValueError("UNSUPPORTED_PCD_COMPRESSION: 请导出 ASCII 或 binary PCD")
        else:
            raise ValueError("INVALID_PCD: DATA 仅支持 ascii 或 binary")
    intensity = columns.get(("intensity", 0), np.zeros(points_count))
    points = np.column_stack([columns[("x", 0)], columns[("y", 0)], columns[("z", 0)], intensity]).astype("<f4")
    points = points[np.isfinite(points[:, :3]).all(axis=1)]
    if not len(points):
        raise ValueError("EMPTY_POINT_CLOUD: PCD 没有有效 XYZ 点")
    return points


def import_pcd(req, directory, control):
    verify_hashes(req["file_hashes"])
    paths = sorted(Path(req["upload_path"]).glob("*.pcd"))
    limit = int(req["course"]["max_import_frames"])
    if not paths or len(paths) > limit:
        raise ValueError("INVALID_PCD_COUNT: PCD 文件数量超出课程范围")
    frames, seen = [], set()
    for index, source in enumerate(paths):
        control.check()
        points = read_pcd(source)
        digest = hashlib.sha256(points.tobytes()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        if shutil.disk_usage(directory).free < points.nbytes + 536870912:
            raise ValueError("DISK_SPACE_LOW: 解析点云时空间不足")
        output = directory / f"cloud-{len(frames):04d}.npy"
        np.save(output, points, allow_pickle=False)
        frames.append({
            "id": f"f{len(frames):04d}", "scene": source.stem,
            "timestamp_ns": index * 100_000_000, "point_count": len(points),
            "path": str(output), "sha256": sha256_file(output),
            "content_sha256": digest, "split": "practice",
        })
        control.stage(f"解析 PCD {index + 1}/{len(paths)}", progress=(index + 1) * 95 // len(paths))
    if not frames:
        raise ValueError("EMPTY_POINT_CLOUD: PCD 全部为空或内容重复")
    hashes = {**req["file_hashes"], **{frame["path"]: frame["sha256"] for frame in frames}}
    return {"manifest": {"frames": frames, "labelled": False, "coordinate_frame": "pcd", "units": "m", "file_hashes": hashes, "import_limit": limit}, "file_hashes": hashes}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    try:
        request = json.loads(args.request.read_text())
        if request.get("kind") != "PCD_IMPORT":
            raise ValueError("INVALID_IMPORT_KIND: 仅支持 PCD 导入")
        result = import_pcd(request, args.result.parent, Controls(args.result.parent))
        write_json(args.result, {"ok": True, "result": result})
    except Exception as exc:
        import traceback
        traceback.print_exc()
        write_json(args.result, {"ok": False, "error": str(exc)})
        raise SystemExit(1)


if __name__ == "__main__":
    main()
