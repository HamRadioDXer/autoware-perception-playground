"""Inspect rosbag2 datasets via ros2 CLI or rosbag2_py."""

import os
import re
import subprocess

_IMAGE_TYPE_HINTS = ("Image", "CompressedImage")


def _is_image_topic_type(msg_type):
    if not msg_type:
        return False
    return any(hint in msg_type for hint in _IMAGE_TYPE_HINTS)


def _normalize_bag_path(bag_path):
    bag_path = os.path.expanduser((bag_path or "").strip())
    if not bag_path:
        raise ValueError("请先选择 rosbag2 目录")
    bag_path = os.path.abspath(bag_path)
    if not os.path.isdir(bag_path):
        raise FileNotFoundError(
            "Bag 目录不存在: {0}\n请用「选择 bag 目录」选择完整路径（例如 /home/wk/Downloads/rosbag2_...）".format(
                bag_path
            )
        )
    return bag_path


def list_topics_from_bag_py(bag_path):
    """Read topic list directly via rosbag2_py (no ros2 CLI subprocess)."""
    import rosbag2_py

    bag_path = _normalize_bag_path(bag_path)
    reader = rosbag2_py.SequentialReader()
    storage_options = rosbag2_py.StorageOptions(uri=bag_path, storage_id="sqlite3")
    converter_options = rosbag2_py.ConverterOptions("", "")
    reader.open(storage_options, converter_options)
    topics = []
    for meta in reader.get_all_topics_and_types():
        topics.append(
            {
                "topic": meta.name,
                "type": meta.type,
                "count": None,
            }
        )
    return {
        "duration": None,
        "message_count": None,
        "topics": topics,
        "raw": "topics from rosbag2_py: {0}".format(
            ", ".join("{0} ({1})".format(t["topic"], t["type"]) for t in topics)
        ),
    }


def run_ros2_bag_info(bag_path):
    bag_path = _normalize_bag_path(bag_path)
    try:
        proc = subprocess.run(
            ["ros2", "bag", "info", bag_path],
            capture_output=True,
            text=True,
            timeout=120,
            env=os.environ.copy(),
        )
    except FileNotFoundError:
        sm_fallback = list_topics_from_bag_py(bag_path)
        sm_fallback["raw"] = (
            "ros2 未在 PATH 中，已改用 rosbag2_py 读取 topic。\n" + sm_fallback["raw"]
        )
        return sm_fallback
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout or "ros2 bag info failed")
    info = parse_bag_info_text(proc.stdout)
    info["raw"] = proc.stdout
    if not info.get("topics"):
        py_info = list_topics_from_bag_py(bag_path)
        info["topics"] = py_info["topics"]
        if not info.get("message_count"):
            info["message_count"] = py_info.get("message_count")
    return info


def parse_bag_info_text(text):
    topics = []
    duration = None
    message_count = None
    # ROS2 Humble: "Topic information: Topic: /cam | Type: sensor_msgs/msg/Image | Count: 123"
    topic_re = re.compile(
        r"Topic:\s+([^\s|]+)\s*\|\s*Type:\s*([^|]+)(?:\s*\|\s*Count:\s*(\d+))?",
        re.IGNORECASE,
    )
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Duration:"):
            duration = line.split(":", 1)[1].strip()
        if line.startswith("Messages:"):
            try:
                message_count = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        if "Topic:" in line and "|" in line:
            match = topic_re.search(line)
            if match:
                topic = match.group(1).strip()
                msg_type = match.group(2).strip()
                count = None
                if match.group(3):
                    try:
                        count = int(match.group(3))
                    except ValueError:
                        pass
                topics.append({"topic": topic, "type": msg_type, "count": count})
                continue
            # Legacy / alternate one-part-per-field layout
            parts = [p.strip() for p in line.split("|")]
            topic = None
            msg_type = None
            count = None
            for part in parts:
                if part.startswith("Topic:"):
                    topic = part.split(":", 1)[1].strip()
                elif "Topic:" in part:
                    topic = part.split("Topic:", 1)[1].strip()
                elif part.startswith("Type:"):
                    msg_type = part.split(":", 1)[1].strip()
                elif part.startswith("Count:"):
                    try:
                        count = int(part.split(":", 1)[1].strip())
                    except ValueError:
                        pass
            if topic:
                topics.append({"topic": topic, "type": msg_type, "count": count})
    return {
        "duration": duration,
        "message_count": message_count,
        "topics": topics,
        "raw": text,
    }


def list_image_topics(bag_info):
    image_topics = []
    for t in bag_info.get("topics", []):
        if _is_image_topic_type(t.get("type") or ""):
            image_topics.append(t["topic"])
    return image_topics


def list_all_topics(bag_info):
    return [t["topic"] for t in bag_info.get("topics", []) if t.get("topic")]
