#!/usr/bin/env python3
"""Reproducibly extract native Autoware teaching sources; never edit upstream."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

PLATFORM = Path(__file__).resolve().parents[1]
UPSTREAM = Path("/home/wk/autoware/src/universe/autoware_universe")
ROOT = PLATFORM / "fusion_ws"


def main():
    tracker = UPSTREAM / "perception/autoware_multi_object_tracker"
    dest = ROOT / "src/teaching_multi_object_tracker"
    if dest.exists():
        raise SystemExit("Teaching copy exists; inspect changes before extracting again")
    shutil.copytree(tracker, dest)
    for name in ("CMakeLists.txt", "package.xml"):
        path = dest / name
        path.write_text(path.read_text().replace("project(autoware_multi_object_tracker)", "project(teaching_multi_object_tracker)").replace("<name>autoware_multi_object_tracker</name>", "<name>teaching_multi_object_tracker</name>"))
    header = dest / "include/autoware/multi_object_tracker/tracker/trackers/tracker_base.hpp"
    header.write_text(header.read_text().replace("public:\n  Tracker(", "public:\n  // Teaching adaptation: each isolated job owns one tracker process.\n  inline static double maximum_lost_sec = 1.0;\n  Tracker("))
    cpp = dest / "lib/tracker/trackers/tracker_base.cpp"
    cpp.write_text(cpp.read_text().replace("constexpr double EXPIRED_TIME_THRESHOLD = 1.0;", "const double EXPIRED_TIME_THRESHOLD = maximum_lost_sec;"))
    node = dest / "src/multi_object_tracker_node.cpp"
    node.write_text(node.read_text().replace("  ////// Get parameters", '  Tracker::maximum_lost_sec = declare_parameter<double>("teaching_maximum_lost_sec", 1.0);\n  if (Tracker::maximum_lost_sec < 0.2 || Tracker::maximum_lost_sec > 3.0)\n    throw std::invalid_argument("teaching_maximum_lost_sec outside [0.2, 3.0]");\n  ////// Get parameters'))
    subprocess.run(["patch", "--batch", "-p1", "-i", str(PLATFORM / "fusion_ws/patches/exact-association-trace.patch")], cwd=dest, check=True)
    # Preserve complete original sources for the two extracted, dependency-light kernels.
    origins = ["perception/autoware_image_projection_based_fusion/src/roi_detected_object_fusion/node.cpp",
               "perception/autoware_image_projection_based_fusion/src/utils/geometry.cpp",
               "perception/autoware_map_based_prediction/lib/path_generator/path_generator.cpp"]
    for name in origins:
        src = UPSTREAM / name
        target = ROOT / "upstream" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    for name in ("LICENSE", "NOTICE"):
        if (UPSTREAM/name).is_file(): shutil.copy2(UPSTREAM/name, ROOT/name)
    sources = list(tracker.rglob("*")) + [UPSTREAM/p for p in origins]
    source_hashes = {str(p.relative_to(UPSTREAM)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources if p.is_file()}
    manifest = {"upstream": str(UPSTREAM), "revision": subprocess.check_output(["git", "-C", str(UPSTREAM), "rev-parse", "HEAD"], text=True).strip(),
        "license": "Apache-2.0", "source_hashes": source_hashes,
        "adaptations": ["Isolated teaching package name; original namespaces retained", "Tracker maximum lost retention parameter [0.2,3.0] seconds; all probability/covariance expiration gates retained", "Export the exact native tracker-to-measurement assignment with full UUID and source index; no nearest-neighbour reconstruction", "ROI confirmation kernel and straight-path kernel use bounded JSON adapter; preserve original source and formula"]}
    (ROOT/"sources.json").write_text(json.dumps(manifest, indent=2)+"\n")
    print(dest)


if __name__ == "__main__": main()
