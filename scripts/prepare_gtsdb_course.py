#!/usr/bin/env python3
"""Build the reproducible EXP07 real-road course package from the authors' GTSDB ZIP.

Run with the vision Python environment. No model training or student writes occur.
Original PPM pixels are preserved as PNG. The official test set stays held out.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
SOURCE_URL = "https://sid.erda.dk/public/archives/ff17dc924eba88d5d01a807357d6614c/FullIJCNN2013.zip"
SOURCE_PAGE = "https://github.com/houbensebastian/GermanTrafficSignBenchmarks"
GROUPS = {
    0: {0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 15, 16},
    1: {11, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31},
    2: {33, 34, 35, 36, 37, 38, 39, 40},
    3: {6, 12, 13, 14, 17, 32, 41, 42},
}
CLASSES = [{"id": i, "name": n} for i, n in enumerate(["prohibitory", "danger", "mandatory", "other_sign"])]
CLASS_ZH = ["禁令标志", "警告标志", "指示标志", "其他标志"]
MAPPING = {old: new for new, values in GROUPS.items() for old in values}


def grouped_split(rows):
    """Keep original test, quarantine train-side duplicates, group train/val by dHash."""
    parent = list(range(len(rows)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    pairs = []
    for i, a in enumerate(rows):
        for j in range(i):
            b = rows[j]
            distance = (int(a["dhash"], 16) ^ int(b["dhash"], 16)).bit_count()
            if a["pixel_sha256"] == b["pixel_sha256"] or distance <= 2:
                parent[root(i)] = root(j)
                pairs.append({"a": a["name"], "b": b["name"], "dhash_distance": distance})
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        groups[root(i)].append(row)
    training, test, excluded = [], [], []
    for group in groups.values():
        gid = "gtsdb-group-" + min(r["original_id"] for r in group)
        has_test = any(int(r["original_id"]) >= 600 for r in group)
        keep = []
        exact = set()
        # Prefer test images when preserving the original benchmark boundary.
        for row in sorted(group, key=lambda r: (int(r["original_id"]) < 600, r["original_id"])):
            if has_test and int(row["original_id"]) < 600:
                excluded.append({"name": row["name"], "reason": "training-side content too similar to official test", "group_id": gid})
                continue
            if row["pixel_sha256"] in exact:
                excluded.append({"name": row["name"], "reason": "exact duplicate within split", "group_id": gid})
                continue
            exact.add(row["pixel_sha256"])
            row["group_id"] = gid
            keep.append(row)
        if has_test:
            for row in keep:
                row["split"] = "test"
            test.extend(keep)
        elif keep:
            training.append(keep)

    target = round(sum(map(len, training)) * .2)
    best, best_cost = None, float("inf")
    rng = random.Random(42)
    for _ in range(500):
        order = list(training)
        rng.shuffle(order)
        val, train = [], []
        for group in order:
            (val if len(val) < target else train).extend(group)
        counts = {part: Counter(c for row in subset for c in set(b["class_id"] for b in row["boxes"]))
                  for part, subset in [("train", train), ("val", val), ("test", test)]}
        if any(counts[p][c] < n for p, n in [("train", 5), ("val", 2), ("test", 2)] for c in range(4)):
            continue
        cost = abs(len(val) - target) * 10 + sum(abs(counts["val"][c] - .2 * (counts["val"][c] + counts["train"][c])) for c in range(4))
        if cost < best_cost:
            best, best_cost = (train, val), cost
    if best is None:
        raise ValueError("Cannot produce valid grouped train/val splits; inspect the source data")
    train, val = best
    for part, subset in [("train", train), ("val", val)]:
        for row in subset:
            row["split"] = part
    return sorted(train + val + test, key=lambda r: r["name"]), excluded, pairs


def main():
    import cv2
    import numpy as np
    import yaml
    from app.calibration_runtime import pixel_hash, sha256_file
    from app.vision_runtime import difference_hash

    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, default=ROOT / "data/vision-course/gtsdb/source/FullIJCNN2013.zip")
    ap.add_argument("--output", type=Path, default=ROOT / "data/vision-course/gtsdb")
    args = ap.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    image_dir = out / "prepared-images"
    image_dir.mkdir(exist_ok=True)
    source_hash = sha256_file(args.source)
    rows = []
    with zipfile.ZipFile(args.source) as archive:
        members = archive.namelist()
        gt_path = next(n for n in members if n.endswith("/gt.txt") and n.count("/") == 1)
        gt_bytes = archive.read(gt_path)
        labels = defaultdict(list)
        for line in gt_bytes.decode("utf-8-sig").splitlines():
            name, left, top, right, bottom, cls = line.strip().split(";")
            cls = int(cls)
            x1, y1, x2, y2 = int(left), int(top), int(right) + 1, int(bottom) + 1
            if cls not in MAPPING or not (0 <= x1 < x2 <= 1360 and 0 <= y1 < y2 <= 800):
                raise ValueError(f"Invalid source annotation: {line}")
            labels[Path(name).stem].append({"class_id": MAPPING[cls], "original_class_id": cls, "bbox_xyxy": [x1, y1, x2, y2]})
        if sum(map(len, labels.values())) != 1213 or {b["original_class_id"] for boxes in labels.values() for b in boxes} != set(range(43)):
            raise ValueError("Expected the complete official annotation revision: 1,213 boxes across 43 classes")
        readme = next(n for n in members if n.lower().endswith("/readme.txt") and n.count("/") == 1)
        readme_bytes = archive.read(readme)
        (out / "SOURCE_README.txt").write_bytes(readme_bytes)
        (out / "source-gt.txt").write_bytes(gt_bytes)
        image_members = sorted(n for n in members if n.count("/") == 1 and n.lower().endswith(".ppm") and Path(n).stem.isdigit())
        if len(image_members) != 900 or {Path(n).stem for n in image_members} != {f"{i:05d}" for i in range(900)}:
            raise ValueError(f"Expected official 900 images, found {len(image_members)}")
        for pos, member in enumerate(image_members):
            original_id = Path(member).stem
            name = f"gtsdb-{original_id}.png"
            path = image_dir / name
            image = cv2.imdecode(np.frombuffer(archive.read(member), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None or image.shape != (800, 1360, 3):
                raise ValueError(f"Unexpected original resolution: {member}")
            if not cv2.imwrite(str(path), image):
                raise OSError(f"Cannot save {path}")
            rows.append({"name": name, "original_id": original_id, "sha256": sha256_file(path),
                         "pixel_sha256": pixel_hash(image), "dhash": difference_hash(image),
                         "width": 1360, "height": 800, "boxes": labels.get(original_id, [])})
            if (pos + 1) % 100 == 0:
                print(f"Converted {pos + 1}/900 original images without resizing", flush=True)
    rows, excluded, pairs = grouped_split(rows)
    test_duplicates = {Path(r["name"]).stem.removeprefix("gtsdb-") for r in excluded
                       if r["reason"] == "exact duplicate within split" and int(Path(r["name"]).stem.removeprefix("gtsdb-")) >= 600}
    if {r["original_id"] for r in rows if r["split"] == "test"} != {f"{i:05d}" for i in range(600, 900)} - test_duplicates:
        raise ValueError("Official test images may only be removed as documented exact duplicates")
    counts = dict(Counter(r["split"] for r in rows))
    counts.update(total=len(rows), boxes=sum(len(r["boxes"]) for r in rows), negative=sum(not r["boxes"] for r in rows))
    class_counts = []
    for cls in CLASSES:
        class_counts.append({**cls, "display_name": CLASS_ZH[cls["id"]], "original_ids": sorted(GROUPS[cls["id"]]),
                             "splits": {part: {"images": sum(any(b["class_id"] == cls["id"] for b in r["boxes"]) for r in rows if r["split"] == part),
                                               "boxes": sum(b["class_id"] == cls["id"] for r in rows if r["split"] == part for b in r["boxes"])}
                                        for part in ("train", "val", "test")}})
    archive_path = out / "gtsdb-teaching.zip"
    temporary = out / "gtsdb-teaching.zip.part"
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED) as archive:
        def put(name, data):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
        put("data.yaml", yaml.safe_dump({"names": [c["name"] for c in CLASSES]}, sort_keys=False))
        put("SOURCE_README.txt", readme_bytes)
        for row in rows:
            put(f"images/{row['split']}/{row['name']}", (image_dir / row["name"]).read_bytes())
            lines = []
            for b in row["boxes"]:
                x1, y1, x2, y2 = b["bbox_xyxy"]
                lines.append(f"{b['class_id']} {(x1+x2)/2720:.10f} {(y1+y2)/1600:.10f} {(x2-x1)/1360:.10f} {(y2-y1)/800:.10f}")
            put(f"labels/{row['split']}/{Path(row['name']).stem}.txt", "\n".join(lines) + ("\n" if lines else ""))
    if temporary.stat().st_size > 2 * 1024 ** 3:
        raise ValueError("Course package exceeds runtime ZIP uncompressed size limit")
    temporary.replace(archive_path)
    manifest = {
        "id": "gtsdb", "version": "gtsdb-4class-v1", "name": "GTSDB 真实道路交通标志",
        "description": "真实德国道路全景图，四大类标志检测；保留原始分辨率和完整框标注。",
        "source_url": SOURCE_PAGE, "download_url": SOURCE_URL,
        "license_note": "原始 ReadMe 允许此数据包用于任何目的；科研使用需引用 Houben 等，IJCNN 2013。保留原作者说明，不将其改称 CC 许可。",
        "citation": "S. Houben, J. Stallkamp, J. Salmen, M. Schlipsing, C. Igel. Detection of Traffic Signs in Real-World Images: The German Traffic Sign Detection Benchmark. IJCNN 2013.",
        "archive": {"name": archive_path.name, "sha256": sha256_file(archive_path), "bytes": archive_path.stat().st_size},
        "source_archive": {"name": args.source.name, "sha256": source_hash, "bytes": args.source.stat().st_size},
        "classes": CLASSES, "class_details": class_counts, "counts": counts, "images": rows,
        "split_policy": {"seed": 42, "official_test_ids": "00600–00899", "validation_fraction_of_original_training": .2,
                         "near_duplicate_hamming_max": 2, "quarantine": excluded, "near_duplicate_pairs": pairs},
        "conversion": {"image": "PPM to lossless PNG; no resize or augmentation", "boxes": "inclusive source right/bottom plus 1, then normalized YOLO xywh", "negative_images": "explicit empty label files", "fine_grained_classes": 43, "teaching_classes": 4},
    }
    temp_manifest = out / "manifest.json.part"
    temp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    temp_manifest.replace(out / "manifest.json")
    print(json.dumps({"counts": counts, "excluded": excluded, "class_details": class_counts, "archive": manifest["archive"]}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
