import copy
import json
from pathlib import Path
from .config import load_yaml
from .calibration_runtime import sha256_file
from .fusion_metrics import validate_reference

NODES = ("detection", "fusion", "tracking", "prediction")


def runtime_files(settings):
    platform = Path(__file__).resolve().parents[2]
    files = [Path(__file__).with_name(name) for name in ("fusion_runtime.py","fusion_native.py","fusion_yolo.py","fusion_geometry.py","fusion_source.py","fusion_metrics.py","perception_runtime.py")]
    files += list((platform/"fusion_ws/src").rglob("*.cpp")) + list((platform/"fusion_ws/src").rglob("*.hpp"))
    files += [platform/"fusion_ws/install/teaching_fusion_adapter/lib/teaching_fusion_adapter/fusion_adapter",
              platform/"fusion_ws/install/teaching_multi_object_tracker/lib/libteaching_multi_object_tracker.so",
              settings.vision_model_root/"yolo26n.pt"]
    files += list(settings.perception_model_root.glob("*_centerpoint_tiny.onnx"))
    return {str(p.resolve()):sha256_file(p) for p in files if p.is_file()}


def defaults(course):
    return {node: {key: spec["default"] for key, spec in fields.items()} for node, fields in course["parameters"].items()}


def prepare_course(settings):
    course = copy.deepcopy(load_yaml(settings.rule_file("EXP08")))
    if sum(course["weights"].values()) != 100: raise ValueError("EXP08 计分权重必须合计 100")
    root = settings.data_root/"perception/fusion/preset"
    manifest = root/"manifest.json"
    if manifest.exists(): course["manifest_sha256"] = sha256_file(manifest)
    release = root/"release.json"
    if release.exists():
        value = json.loads(release.read_text())
        if value["manifest_sha256"] == course.get("manifest_sha256") and value["course_version"] == course["version"] and validate_reference(value["metrics"]) and value.get("counterexamples_passed") and value.get("runtime_files") == runtime_files(settings):
            course["release"] = value
    course["grading_available"] = bool(course.get("release"))
    return course


def validate_parameters(value, course):
    if set(value) != set(NODES): raise ValueError("参数节点不完整")
    for node, fields in course["parameters"].items():
        if set(value[node]) != set(fields): raise ValueError("未知或缺少参数")
        for key, spec in fields.items():
            v = value[node][key]
            if spec.get("kind") == "boolean":
                if type(v) is not bool: raise ValueError("开关必须为布尔值")
            elif type(v) not in (int,float) or not __import__("math").isfinite(v): raise ValueError("参数必须是有限数值")
            elif "choices" in spec and v not in spec["choices"]: raise ValueError("参数不在可选范围")
            elif "min" in spec and not spec["min"] <= v <= spec["max"]: raise ValueError("参数超出课程范围")
    return copy.deepcopy(value)
