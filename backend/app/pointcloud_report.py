"""Frozen, server-rendered XY representative views; no browser screenshots needed."""

import base64, io
import numpy as np
from PIL import Image, ImageDraw
from .perception_metrics import corners


def representative(source_path, output_path, objects):
    image = Image.new("RGB", (1100, 460), "#0c1825")
    draw = ImageDraw.Draw(image)
    for offset, path, color in (
        (0, source_path, "#60b9a4"),
        (550, output_path, "#77c8bd"),
    ):
        pts = np.load(path, mmap_mode="r", allow_pickle=False)

        def xy(x, y):
            return (int(offset + 275 - y * 5), int(265 - x * 5))

        for k in range(-50, 51, 10):
            draw.line([xy(-50, k), xy(50, k)], fill="#20374a")
            draw.line([xy(k, -50), xy(k, 50)], fill="#20374a")
        for x, y, z, _ in pts[:: max(1, len(pts) // 25000)]:
            u, v = xy(x, y)
            if offset <= u < offset + 550 and 0 <= v < 460:
                draw.point((u, v), fill=color)
        if offset:
            for box in objects:
                draw.line(
                    [xy(x, y) for x, y in corners(box)] + [xy(*corners(box)[0])],
                    fill="#ffd178",
                    width=2,
                )
        draw.text((offset + 12, 10), "SOURCE" if not offset else "OUTPUT", fill="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


METRIC_NAMES = {
    "selection_correctness": "裁剪判定正确率",
    "target_retention": "最弱目标保留率",
    "geometry_coverage": "几何覆盖率",
    "reduction_valid": "有效降采样",
    "noise_f1": "噪声 F1",
    "ground_f1": "地面 F1",
    "obstacle_retention": "最弱障碍保留率",
    "geometry_f1": "几何 F1",
}


def parameter_rows(course, exercise, baseline, variant):
    from .pointcloud_course import effective

    names = {
        "sampling": "降采样方法",
        "denoising": "去噪方法",
        "ground": "地面分割方法",
        "downsample": "降采样开关",
        "denoise": "去噪开关",
    }
    choices = {
        "voxel": "体素",
        "random": "固定种子随机",
        "statistical": "统计离群",
        "radius": "半径离群",
        "ray": "射线法",
        "ransac": "RANSAC",
    }

    def flatten(p):
        out = {}
        for group, value in effective(exercise, p).items():
            if isinstance(value, dict):
                for k, v in value.items():
                    out[(group, k)] = v
            else:
                out[(group, "")] = value
        return out

    a, b = flatten(baseline), flatten(variant)
    rows = []

    def display(v):
        return (
            ("启用" if v else "停用") if isinstance(v, bool) else choices.get(str(v), v)
        )

    for group, key in dict.fromkeys([*a, *b]):
        spec = course["parameters"].get(group, {}).get(key, {})
        name = spec.get("label", names.get(key if group == "enabled" else group, key))
        rows.append(
            dict(
                name=name,
                unit=spec.get("unit", ""),
                baseline=display(a.get((group, key), "—")),
                value=display(b.get((group, key), "—")),
                changed=a.get((group, key)) != b.get((group, key)),
            )
        )
    return rows
