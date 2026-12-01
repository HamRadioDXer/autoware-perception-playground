"""Read-only geometry diagnostic: overlay real T4 world annotations in ego coordinates.
No labels or reference scores are created. Human-class mapping requires instance.json.
"""

import base64
import json
import math
from pathlib import Path
import sqlite3
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.perception_runtime import rotation, representative_views
from app.perception_metrics import evaluate

course = ROOT / "data/perception/preset/source/scene_10"
verification = ROOT / "data/verification/exp06-20260926"
con = sqlite3.connect(f"file:{verification/'platform/platform.db'}?mode=ro", uri=True)
ds = json.loads(
    con.execute(
        "select manifest_json from perception_datasets where id=?",
        ("e7a73a479e5249baaaedcdacf33615df",),
    ).fetchone()[0]
)
by_time = {
    int(d["timestamp"]) * 1000: d
    for d in json.loads((course / "annotation/sample_data.json").read_text())
    if d["fileformat"] == "pcd.bin"
}
ego = {
    d["token"]: d for d in json.loads((course / "annotation/ego_pose.json").read_text())
}
annotations = json.loads((course / "annotation/sample_annotation.json").read_text())
outputs = {}
for (raw,) in con.execute(
    "select snapshot_json from perception_runs where dataset_id=? and kind='PRACTICE'",
    ("e7a73a479e5249baaaedcdacf33615df",),
):
    r = json.loads(raw)
    for fid, algorithms in r["frames"].items():
        outputs.setdefault(fid, {}).update(algorithms)
frames = []
for f in ds["frames"][:2]:
    d = by_time[f["timestamp_ns"]]
    e = ego[d["ego_pose_token"]]
    r = rotation(e["rotation"])
    t = np.array(e["translation"])
    truth = []
    for ann in annotations:
        if ann["sample_token"] != d["sample_token"] or ann.get("num_lidar_pts", 0) < 1:
            continue
        pos = r.T @ (np.array(ann["translation"]) - t)
        rr = r.T @ rotation(ann["rotation"])
        w, l, h = ann["size"]
        truth.append(
            {
                "id": ann["token"],
                "center": pos.tolist(),
                "size": [l, w, h],
                "yaw": math.atan2(rr[1, 0], rr[0, 0]),
                "label": "UNKNOWN",
            }
        )
    frames.append({**f, "truth": truth})
metrics = {
    a: evaluate(
        [
            {
                "frame_id": f["id"],
                "objects": outputs[f["id"]][a]["objects"],
                "truth": [
                    t
                    for t in f["truth"]
                    if all(
                        [-50, -50, -4][i] <= t["center"][i] <= [50, 50, 6][i]
                        for i in range(3)
                    )
                ],
            }
            for f in frames
        ]
    )
    for a in ("cluster", "centerpoint")
}
views = representative_views(
    frames, outputs, metrics, ["cluster", "centerpoint"], [-50, -50, -4, 50, 50, 6]
)
for view in views:
    target = verification / f"geometry-{view['frame_id']}-{view['algorithm']}.png"
    target.write_bytes(base64.b64decode(view["image"].split(",", 1)[1]))
print(
    json.dumps(
        {
            "scope": "geometry-only diagnostic on two practice frames, not held-out reference or class scoring",
            "geometry_metrics": {a: m["geometry"] for a, m in metrics.items()},
        },
        indent=2,
    )
)
