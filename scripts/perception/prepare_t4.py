"""Convert the fixed official T4 sample to owned frame IDs, labels and splits.
T4 annotations are in the world frame; dimensions are width/length/height.
The normalized points and boxes are both transformed into the sample ego frame.
"""

import argparse, collections, hashlib, json, math, pathlib, sys
import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "backend"))
from app.perception_runtime import rotation
from app.calibration_runtime import sha256_file, write_json

p = argparse.ArgumentParser()
p.add_argument("--root", type=pathlib.Path, required=True)
p.add_argument("--consume-source-clouds", action="store_true")
a = p.parse_args()
root = a.root.resolve()
source = root / "source"
out = root / "clouds"
out.mkdir(exist_ok=True)
frames = []
seen = set()
source_hashes = {}
excluded = []
labels = {
    "car": "CAR",
    "truck": "TRUCK",
    "bus": "BUS",
    "bicycle": "BICYCLE",
    "cyclist": "BICYCLE",
    "pedestrian": "PEDESTRIAN",
}
for scene in sorted(source.glob("scene_*")):

    def load(name):
        return json.loads((scene / "annotation" / f"{name}.json").read_text())

    def mapping(name):
        return {x["token"]: x for x in load(name)}

    cats = mapping("category")
    instances = mapping("instance")
    ego = mapping("ego_pose")
    calibs = mapping("calibrated_sensor")
    anns = collections.defaultdict(list)
    for f in (scene / "annotation").glob("*.json"):
        source_hashes[str(f.relative_to(root))] = sha256_file(f)
    for ann in load("sample_annotation"):
        anns[ann["sample_token"]].append(ann)
    data = sorted(
        [
            d
            for d in load("sample_data")
            if d["fileformat"] == "pcd.bin"
            and d["is_key_frame"]
            and d.get("is_valid", True)
        ],
        key=lambda d: d["timestamp"],
    )
    if len(data) != 200:
        raise ValueError(
            f"{scene.name}: expected 200 authoritative key frames; got {len(data)}"
        )
    boundary = data[int(len(data) * 0.8)]["timestamp"]
    for index, d in enumerate(data):
        path = scene / d["filename"]
        fid = f"{scene.name}-{index:04d}"
        target = out / f"{fid}.npy"
        meta = out / f"{fid}.json"
        # Reuse a normalized frame only with its recorded hash (idempotent preparation).
        if target.exists() and meta.exists():
            prior = json.loads(meta.read_text())
            if sha256_file(target) != prior["sha256"]:
                raise ValueError("Normalized data changed")
            digest = prior["content_sha256"]
            raw_hash = prior["source_sha256"]
        else:
            raw_hash = sha256_file(path)
            raw = np.fromfile(path, dtype="<f4")
            if len(raw) % 5:
                raise ValueError("Invalid T4 point record stride")
            points = np.ascontiguousarray(raw.reshape(-1, 5)[:, :4])
            points = points[np.isfinite(points).all(1)]
            calib = calibs[d["calibrated_sensor_token"]]
            points[:, :3] = points[:, :3] @ rotation(calib["rotation"]).T + np.array(
                calib["translation"]
            )
            digest = hashlib.sha256(points.tobytes()).hexdigest()
            np.save(target, points, allow_pickle=False)
            prior = {
                "sha256": sha256_file(target),
                "content_sha256": digest,
                "source_sha256": raw_hash,
                "point_count": len(points),
            }
            write_json(meta, prior)
        source_hashes[str(path.relative_to(root))] = raw_hash
        if digest in seen:
            excluded.append({"id": fid, "reason": "duplicate_content"})
            continue
        seen.add(digest)
        # Continuous final 20% held out per scene. Discard a 2-second gap before it.
        split = "evaluation" if d["timestamp"] >= boundary else "practice"
        if split == "practice" and d["timestamp"] > boundary - 2000000:
            excluded.append({"id": fid, "reason": "temporal_gap"})
            continue
        e = ego[d["ego_pose_token"]]
        re = rotation(e["rotation"])
        te = np.asarray(e["translation"])
        truth = []
        for ann in anns[d["sample_token"]]:
            label = labels.get(
                cats[instances[ann["instance_token"]]["category_token"]]["name"]
            )
            if not label:
                raise ValueError("Unsupported ground truth class")
            if ann.get("num_lidar_pts", 0) < 1:
                continue
            position = re.T @ (np.array(ann["translation"]) - te)
            rr = re.T @ rotation(ann["rotation"])
            w, l, h = ann["size"]
            truth.append(
                {
                    "id": ann["token"],
                    "label": label,
                    "center": position.tolist(),
                    "size": [l, w, h],
                    "yaw": math.atan2(rr[1, 0], rr[0, 0]),
                    "num_lidar_pts": ann["num_lidar_pts"],
                }
            )
        frames.append(
            {
                "id": fid,
                "scene": scene.name,
                "timestamp_ns": int(d["timestamp"]) * 1000,
                "point_count": prior["point_count"],
                "path": str(target),
                "sha256": prior["sha256"],
                "content_sha256": digest,
                "split": split,
                "truth": truth,
            }
        )
        if a.consume_source_clouds:
            path.unlink(missing_ok=True)
    if a.consume_source_clouds:
        # Gap frames are intentionally excluded from either split; source cloud metadata is retained.
        for d in data:
            path = scene / d["filename"]
            if (out / f"{scene.name}-{data.index(d):04d}.npy").exists():
                path.unlink(missing_ok=True)
if len({f["scene"] for f in frames}) != 3:
    raise ValueError("The official course must include all three scenes")
manifest = {
    "name": "T4 城市场景 · 公开人工标注",
    "version": "t4-lidar-sample-v1",
    "labelled": True,
    "coordinate_frame": "base_link",
    "units": "m",
    "source_url": "https://autoware-files.s3.us-west-2.amazonaws.com/dataset/lidar_detection_sample_dataset.tar.gz",
    "source_frame_count": 600,
    "split_policy": "continuous last 20 percent of each scene, >=2 s gap; duplicate content excluded",
    "frames": frames,
    "excluded": excluded,
    "source_sha256": source_hashes,
    "coordinate_transform": "sensor points -> calibrated_sensor -> sample ego; world GT -> inverse ego; T4 wlh -> lwh",
}
write_json(root / "manifest.json", manifest)
print(
    json.dumps(
        {
            "frames": len(frames),
            "practice": sum(f["split"] == "practice" for f in frames),
            "evaluation": sum(f["split"] == "evaluation" for f in frames),
            "excluded": len(excluded),
        },
        ensure_ascii=False,
    )
)
