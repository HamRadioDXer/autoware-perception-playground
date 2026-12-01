"""Publish an EXP03 course only after native measured references and negative checks."""

import argparse, json, copy
from pathlib import Path
import yaml
from types import SimpleNamespace
from .calibration_runtime import Controls, write_json, sha256_file
from .pointcloud_course import generate_standard, defaults, REQUIRED, EXERCISES
from .pointcloud_course import sha256_json
from .pointcloud_runtime import execute


def publish(settings):
    root = settings.data_root / "perception"
    dest = root / "exp03"
    dest.mkdir(parents=True, exist_ok=True)
    c = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/exp03.yaml").read_text()
    )
    source = json.loads((root / "preset/manifest.json").read_text())
    manifest = {
        **source,
        "name": "EXP03 · T4 真实点云",
        "version": c["dataset_version"],
        "frames": [f for f in source["frames"] if f["split"] == "practice"][
            : c["practice_frame_limit"]
        ],
    }
    write_json(dest / "manifest.json", manifest)
    standards = [
        generate_standard(dest / "standards", c["seed"] + i, i, "evaluation")
        for i in range(2)
    ]
    examples = [generate_standard(dest / "standards", c["seed"] + 100, 0, "practice")]
    write_json(
        dest / "standards.json",
        {
            "frames": standards,
            "examples": examples,
            "coordinate_frame": "base_link",
            "units": "m",
        },
    )
    references = {}
    runs = {}
    negative = {}

    def run(e, p, name):
        directory = dest / "baseline" / name
        directory.mkdir(parents=True, exist_ok=True)
        frames = standards
        hashes = {
            f[k]: f["sha256" if k == "path" else "labels_sha256"]
            for f in frames
            for k in ("path", "labels_path")
        }
        req = dict(
            exercise=e,
            parameters=p,
            scope="assessment",
            dataset_digest=sha256_json(manifest),
            parameter_digest=sha256_json(p),
            configuration_sha256=sha256_json(c),
            course=c,
            frames=frames,
            file_hashes=hashes,
        )
        result = execute(req, directory, Controls(directory))
        write_json(directory / "result.json", result)
        print(name, result["quality"], flush=True)
        return result

    for e in EXERCISES:
        r = run(e, defaults(c, e), e)
        runs[e] = {
            "result_path": r["result_path"],
            "sha256": sha256_file(Path(r["result_path"])),
            "runtime": r["runtime"],
        }
        if e in REQUIRED:
            references[e] = r["quality"]
    bad = {e: defaults(c, e) for e in REQUIRED}
    bad["crop"]["crop"].update(min_x=-50, max_x=-40)
    bad["downsample"]["sampling"] = "random"
    bad["downsample"]["downsample"]["sample_count"] = 100
    bad["statistical"]["statistical"].update(mean_k=100, stddev=0.1)
    bad["ray"]["ray"].update(
        ground_height=0.5, general_max_slope=20.0, local_max_slope=15.0
    )
    bad["cluster"]["cluster"]["tolerance"] = 2.0
    bad["pipeline"]["enabled"].update(downsample=False, denoise=False, ground=False)
    for e, p in bad.items():
        r = run(e, p, "negative-" + e)
        ref = references[e]
        negative[e] = {
            "metrics": r["quality"],
            "rejected": min(r["quality"][k] / v for k, v in ref.items())
            < c["reference_fraction"],
        }
    if references["ray"]["obstacle_retention"] < 0.5:
        raise ValueError("Reference removes too many obstacles")
    if not all(
        ref and all(0 < v <= 1 for v in ref.values()) for ref in references.values()
    ):
        raise ValueError("Invalid measured references")
    write_json(dest / "negative-checks.json", negative)
    if not all(x["rejected"] for x in negative.values()):
        raise ValueError(
            "NEGATIVE_CHECKS_FAILED: revise teaching fixtures; do not lower thresholds"
        )
    release = dict(
        version=c["version"],
        configuration_sha256=sha256_json(c),
        manifest_name="exp03/manifest.json",
        manifest_sha256=sha256_file(dest / "manifest.json"),
        standards_name="exp03/standards.json",
        standards_sha256=sha256_file(dest / "standards.json"),
        references=references,
        runs=runs,
        negative_checks_passed=True,
    )
    write_json(dest / "release.json", release)
    print("Published", dest / "release.json", flush=True)


if __name__ == "__main__":
    import os

    publish(
        SimpleNamespace(
            data_root=Path(
                os.getenv(
                    "APP_DATA_ROOT", str(Path(__file__).resolve().parents[2] / "data")
                )
            )
        )
    )
