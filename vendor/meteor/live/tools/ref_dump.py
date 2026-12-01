#!/usr/bin/env python3
"""Independent check of meteor_live: re-run the frames meteor_live dumped through the
official Python runtime (deploy/runtime.py) and compare lane map + raw ego vector.

    PYTHONPATH=~/meteor python3 tools/ref_dump.py --engine E --rig rig.json --dump DIR

meteor_live --dump writes f<hub_seq>_lane.png / _ego.bin / .json for inferences whose
cameras all carried the same replay frame (hub_seq = frame + 1). Here the same frame is
built straight from the scene JPEGs (absent slots = zeros, geometry from the manifest)
with the same v0, and both runtimes must agree.
"""
import argparse
import glob
import json
import os

import cv2
import numpy as np

from deploy.runtime import MeteorRT

CAMS = ["CAM_FRONT_WIDE", "CAM_FRONT_LEFT", "CAM_FRONT_RIGHT", "CAM_BACK_WIDE",
        "CAM_BACK_LEFT", "CAM_BACK_RIGHT", "CAM_FRONT_NARROW", "CAM_BACK_NARROW"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--rig", required=True)
    ap.add_argument("--dump", required=True)
    ap.add_argument("--max", type=int, default=20)
    a = ap.parse_args()
    rig = json.load(open(a.rig))
    man = json.load(open(rig["manifest"]))
    scene = os.path.dirname(rig["manifest"])
    absent = {c for c in CAMS if rig["slots"].get(c, {"absent": True}).get("absent", False)}
    K = np.stack([np.array(man["cams"][c]["K"], np.float32) for c in CAMS])[None]
    T = np.stack([np.linalg.inv(np.array(man["cams"][c]["T_ego_cam"], np.float32)) for c in CAMS])[None]
    frames = {f.get("frame", i): f for i, f in enumerate(man["frames"])}
    rt = MeteorRT(a.engine)
    dumps = sorted(glob.glob(os.path.join(a.dump, "f*.json")),
                   key=lambda p: int(os.path.basename(p)[1:-5]))[:a.max]
    if not dumps:
        raise SystemExit("no dumps in " + a.dump)
    agree, ego_d = [], []
    for p in dumps:
        meta = json.load(open(p))
        fr = frames[meta["hub_seq"] - 1]
        imgs = np.zeros((1, 8, 3, 432, 768), np.uint8)
        for i, c in enumerate(CAMS):
            if c in absent:
                continue
            bgr = cv2.imread(os.path.join(scene, fr["imgs"][c]))
            if bgr.shape[:2] != (432, 768):
                bgr = cv2.resize(bgr, (768, 432), interpolation=cv2.INTER_AREA)
            imgs[0, i] = bgr[:, :, ::-1].transpose(2, 0, 1)
        rt.reset()
        out = rt.infer(imgs, K, T, np.float32(meta["v0"]))
        lane_ref = np.asarray(out["lane"]).reshape(800, 500)
        base = p[:-5]
        lane_live = cv2.imread(base + "_lane.png", cv2.IMREAD_UNCHANGED)
        ego_live = np.fromfile(base + "_ego.bin", np.float32)
        ego_ref = np.asarray(out["ego"], np.float32).ravel()
        agree.append(float((lane_live == lane_ref).mean()))
        ego_d.append(float(np.abs(ego_live - ego_ref).max()))
        print(f"frame {meta['hub_seq'] - 1:4d}: lane agreement {agree[-1]:.5f}  ego max|d| {ego_d[-1]:.5f}")
    ok = min(agree) > 0.999 and max(ego_d) < 0.05
    print(f"{len(agree)} frames: lane agreement min {min(agree):.5f} mean {np.mean(agree):.5f}, "
          f"ego max|d| {max(ego_d):.5f} -> {'MATCH' if ok else 'MISMATCH'}")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
