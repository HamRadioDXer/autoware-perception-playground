#!/usr/bin/env python3
"""Actual native-node checks on explicitly synthetic known motion, not KITTI quality."""
import copy
import json
import math
from pathlib import Path
import sys
import tempfile
import numpy as np
import rclpy

PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLATFORM / "backend"))
from app.calibration_runtime import Controls, write_json
from app.fusion_native import NativeTracker, JsonProcess
from app.fusion_geometry import box_transform
from app.perception_runtime import native_resource


def main():
    proof = {"source": "generated known-motion fixture; not real-scene accuracy evidence"}
    with tempfile.TemporaryDirectory(prefix="exp08-native-accept-") as temporary:
        directory = Path(temporary)
        control = Controls(directory)
        adapter = JsonProcess([str(PLATFORM / "fusion_ws/install/teaching_fusion_adapter/lib/teaching_fusion_adapter/fusion_adapter")], directory / "adapter.log", control)
        try:
            tracked = {"id": "known", "center": [10, 2, 1], "yaw": math.pi / 2, "velocity_body": [2, 1]}
            path = adapter.call({"operation": "prediction", "tracks": [tracked], "horizon": 3, "interval": .2})[0]["prediction"]
            assert np.allclose(path[-1]["position"], [7, 8, 1], atol=1e-8)
            assert path[0]["t"] == 0 and math.isclose(path[-1]["t"], 3)
            proof["constant_velocity"] = {"expected_end": [7, 8, 1], "actual_end": path[-1]["position"], "passed": True}
            boxes = [{"id": "outside", "label": "CAR", "roi": None, "confidence": .4},
                     {"id": "unconfirmed", "label": "CAR", "roi": [0, 0, 20, 30], "confidence": .4}]
            result = adapter.call({"operation": "fusion", "objects": boxes, "detections": [],
                "parameters": {"enabled": True, "high_confidence": .6, "iou": .3}})
            assert [x["id"] for x in result["objects"]] == ["outside"]
            proof["fusion_no_invented_3d"] = result["associations"]
            with native_resource(control):
                rclpy.init()
                tracker = NativeTracker({"association_scale": 1., "max_lost_sec": 1.}, directory, control)
                history = []
                try:
                    # Ego moves 2 m/s. One world-static car, two cars cross in x
                    # on separate lanes; a 0.2 s occlusion exercises native coasting.
                    for i in range(71):
                        t = i * .1
                        pose = np.eye(4); pose[0, 3] = 2 * t
                        objects = [
                            {"id": "static", "label": "CAR", "center": [25, 8, 1], "size": [4, 1.8, 1.6], "yaw": 0., "confidence": .9},
                            {"id": "east", "label": "CAR", "center": [15 + 2 * t, -3, 1], "size": [4, 1.8, 1.6], "yaw": 0., "confidence": .9},
                            {"id": "west", "label": "CAR", "center": [29 - 2 * t, 0, 1], "size": [4, 1.8, 1.6], "yaw": math.pi, "confidence": .9},
                        ]
                        if i in (40, 41): objects = [o for o in objects if o["id"] != "east"]
                        local = [box_transform(o, np.linalg.inv(pose)) for o in objects]
                        output = tracker.infer(local, {"timestamp_ns": int(i * 1e8), "world_from_lidar": pose.tolist()})
                        history.append(output)
                    static = [o for frame in history[30:] for o in frame if o["source_object_id"] == "static"]
                    east = [o for frame in history[30:] for o in frame if o["source_object_id"] == "east"]
                    west = [o for frame in history[30:] for o in frame if o["source_object_id"] == "west"]
                    assert static and east and west
                    assert max(o["speed_mps"] for o in static) < .1, "Ego motion became target velocity"
                    assert max(abs(o["speed_mps"] - 2) for o in east + west) < .25
                    assert len({o["id"] for o in east}) == 1 and len({o["id"] for o in west}) == 1
                    east_id = east[0]["id"]
                    assert any(o["id"] == east_id and o["state"] == "coasting" for o in history[40])
                    proof["native_tracker"] = {"frames": 71, "ego_speed_mps": 2,
                        "static_max_speed_mps": max(o["speed_mps"] for o in static),
                        "moving_speed_error_max_mps": max(abs(o["speed_mps"] - 2) for o in east + west),
                        "crossing_ids_stable": True, "short_occlusion_recovered": True}
                finally:
                    tracker.close(); rclpy.shutdown()
        finally:
            adapter.close()
    target = PLATFORM / "docs/acceptance/exp08-native.json"
    write_json(target, proof)
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    main()
