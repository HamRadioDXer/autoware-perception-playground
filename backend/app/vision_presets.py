"""Server-installed visual teaching data; no student-controlled paths or splits."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from .errors import DomainValidationError

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_NAME = re.compile(r"gtsdb-\d{5}\.png\Z")


def _normalized_boxes(boxes, width, height, class_count):
    if not isinstance(boxes, list) or len(boxes) > 1000:
        raise ValueError("invalid annotation list")
    normalized = []
    for box in boxes:
        cls, coords = box["class_id"], box["bbox_xyxy"]
        if type(cls) is not int or not 0 <= cls < class_count or not isinstance(coords, list) or len(coords) != 4:
            raise ValueError("invalid annotation class or coordinates")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in coords):
            raise ValueError("non-finite annotation coordinates")
        x1, y1, x2, y2 = coords
        if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
            raise ValueError("annotation outside image")
        normalized.append((cls, x1 / width, y1 / height, x2 / width, y2 / height))
    return normalized


def _boxes_match(wanted, actual):
    """Find a one-to-one tolerance match without sorting rounded coordinates."""
    if len(wanted) != len(actual):
        return False
    candidates = [[j for j, box in enumerate(actual) if expected[0] == box[0]
                   and all(abs(a - b) <= 1e-9 for a, b in zip(expected[1:], box[1:]))]
                  for expected in wanted]
    left_match, right_match = [-1] * len(wanted), [-1] * len(actual)
    for start in range(len(wanted)):
        # Augmenting paths also handle near-coincident boxes whose candidate
        # matches overlap. A greedy match could incorrectly consume the only
        # partner of a later box; iterative traversal avoids recursion limits.
        queue, seen, parent, free = [start], {start}, {}, -1
        while queue and free == -1:
            left = queue.pop()
            for right in candidates[left]:
                if right in parent:
                    continue
                parent[right] = left
                partner = right_match[right]
                if partner == -1:
                    free = right
                    break
                if partner not in seen:
                    queue.append(partner)
                    seen.add(partner)
        if free == -1:
            return False
        while free != -1:
            left = parent[free]
            previous = left_match[left]
            left_match[left], right_match[free] = free, left
            free = previous
    return True


def validate_manifest(value):
    """Validate the installed metadata again when it becomes a frozen job input."""
    try:
        if value["id"] != "gtsdb" or value["version"] != "gtsdb-4class-v1":
            raise ValueError("unknown course dataset")
        for key in ("name", "description", "source_url", "license_note"):
            if not isinstance(value[key], str) or not value[key].strip():
                raise ValueError("missing provenance")
        archive = value["archive"]
        if archive["name"] != "gtsdb-teaching.zip" or not _SHA.fullmatch(archive["sha256"]):
            raise ValueError("invalid archive identity")
        if type(archive["bytes"]) is not int or not 0 < archive["bytes"] <= 4 * 1024**3:
            raise ValueError("invalid archive size")
        classes = value["classes"]
        if len(classes) != 4 or [c["id"] for c in classes] != list(range(4)):
            raise ValueError("invalid class mapping")
        if any(not isinstance(c["name"], str) or not c["name"].strip() for c in classes):
            raise ValueError("invalid class name")
        if len({c["name"] for c in classes}) != 4:
            raise ValueError("duplicate class")
        images = value["images"]
        if not isinstance(images, list) or not 20 <= len(images) <= 2000:
            raise ValueError("invalid image count")
        names, pixels, groups, counts = set(), set(), {}, Counter()
        for image in images:
            if not _NAME.fullmatch(image["name"]) or image["name"] in names:
                raise ValueError("invalid or duplicate image name")
            if not _SHA.fullmatch(image["sha256"]) or not _SHA.fullmatch(image["pixel_sha256"]):
                raise ValueError("invalid image hash")
            if image["pixel_sha256"] in pixels:
                raise ValueError("duplicate image pixels")
            if image["split"] not in ("train", "val", "test"):
                raise ValueError("invalid fixed split")
            if (type(image["width"]) is not int or type(image["height"]) is not int
                    or min(image["width"], image["height"]) < 1 or image["width"] * image["height"] > 40_000_000):
                raise ValueError("invalid image dimensions")
            if "boxes" in image:
                _normalized_boxes(image["boxes"], image["width"], image["height"], len(classes))
            group = image["group_id"]
            if not isinstance(group, str) or not group or len(group) > 128:
                raise ValueError("invalid image group")
            if group in groups and groups[group] != image["split"]:
                raise ValueError("group spans multiple splits")
            groups[group] = image["split"]
            names.add(image["name"])
            pixels.add(image["pixel_sha256"])
            counts[image["split"]] += 1
        declared = value["counts"]
        if declared["total"] != len(images) or any(declared[p] != counts[p] or not counts[p] for p in ("train", "val", "test")):
            raise ValueError("split counts do not match manifest")
        if any(type(declared[k]) is not int or declared[k] < 0 for k in ("boxes", "negative")) or declared["negative"] > len(images):
            raise ValueError("invalid label counts")
        if all("boxes" in image for image in images) and (
                sum(len(image["boxes"]) for image in images) != declared["boxes"]
                or sum(not image["boxes"] for image in images) != declared["negative"]):
            raise ValueError("manifest annotation counts do not match")
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise DomainValidationError("PRESET_MANIFEST_INVALID", "交通标志课程数据清单无效，请管理员重新部署") from exc
    return value


def load_traffic_sign(settings, *, verify_archive=False):
    directory = settings.data_root / "vision-course" / "gtsdb"
    manifest_path = directory / "manifest.json"
    archive_path = directory / "gtsdb-teaching.zip"
    try:
        if manifest_path.is_symlink() or archive_path.is_symlink() or manifest_path.stat().st_size > 4 * 1024**2:
            raise ValueError("invalid installed manifest")
        manifest = validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
        if not archive_path.is_file() or archive_path.stat().st_size != manifest["archive"]["bytes"]:
            raise ValueError("archive missing or wrong size")
        if verify_archive:
            digest = hashlib.sha256()
            with archive_path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != manifest["archive"]["sha256"]:
                raise DomainValidationError("PRESET_HASH_MISMATCH", "交通标志课程数据包哈希不一致，请管理员重新部署")
    except (OSError, ValueError) as exc:
        raise DomainValidationError("PRESET_UNAVAILABLE", "本机真实交通标志课程数据尚未部署完整") from exc
    return archive_path, manifest


def public_preset(manifest, *, available=True):
    return {"kind": "traffic_sign", "available": available,
            **{key: copy.deepcopy(manifest[key]) for key in ("name", "description", "counts", "classes", "source_url", "license_note")}}


def available_presets(settings):
    # Overview polling only reads the small manifest and file metadata. The full
    # archive hash is verified before creating a dataset and again by the worker.
    try:
        _, manifest = load_traffic_sign(settings)
        return [public_preset(manifest)]
    except DomainValidationError:
        return [{"kind": "traffic_sign", "name": "GTSDB 真实道路交通标志", "available": False,
                 "description": "真实道路全景图，包含禁令、警告、指示及其他交通标志。", "counts": {}, "classes": [],
                 "source_url": "https://benchmark.ini.rub.de/gtsdb_dataset.html", "license_note": "来源与使用说明随课程数据包提供。"}]


def verify_imported_course(manifest, frames, names):
    """All fixed splits come from the frozen installed manifest, never the ZIP."""
    validate_manifest(manifest)
    expected = {image["name"]: image for image in manifest["images"]}
    if names != [c["name"] for c in manifest["classes"]] or len(frames) != len(expected):
        raise DomainValidationError("PRESET_IMPORT_MISMATCH", "课程图片数量或类别与固定清单不一致")
    seen = set()
    for frame in frames:
        name = frame.get("source_name")
        source = expected.get(name)
        if (source is None or name in seen or frame.get("pixel_sha256") != source["pixel_sha256"]
                or frame.get("width") != source["width"] or frame.get("height") != source["height"]
                or frame.get("annotation_status") != "reviewed"):
            raise DomainValidationError("PRESET_IMPORT_MISMATCH", "课程图片、尺寸、内容哈希或标注确认与固定清单不一致")
        if "boxes" in source:
            try:
                wanted = _normalized_boxes(source["boxes"], source["width"], source["height"], len(names))
                actual = _normalized_boxes(frame.get("annotations"), source["width"], source["height"], len(names))
                # The package writes YOLO xywh with ten decimal places. Compare
                # normalized xyxy so conversion roundoff is allowed at every
                # resolution, while changed classes/coordinates are rejected.
                if not _boxes_match(wanted, actual):
                    raise ValueError("annotation differs from installed original")
            except (KeyError, TypeError, ValueError) as exc:
                raise DomainValidationError("PRESET_IMPORT_MISMATCH", "课程逐图目标框数量、类别或坐标与固定清单不一致") from exc
        seen.add(name)
    if (sum(len(frame.get("annotations", [])) for frame in frames) != manifest["counts"]["boxes"]
            or sum(not frame.get("annotations") for frame in frames) != manifest["counts"]["negative"]):
        raise DomainValidationError("PRESET_IMPORT_MISMATCH", "课程目标框与无目标图片数量不一致")
    return expected
