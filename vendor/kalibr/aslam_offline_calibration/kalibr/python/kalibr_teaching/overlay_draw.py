"""Draw calibration target detection overlays for teaching UI (no cv2.imshow)."""

import cv2
import numpy as np


def _to_bgr(image):
    if image is None:
        return None
    if len(image.shape) == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
    return image.copy()


def blur_score(gray):
    if gray is None or gray.size == 0:
        return 0.0
    if len(gray.shape) == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def failure_hint(success, corner_count, blur_var, min_corners=20):
    if success:
        if corner_count < min_corners:
            return "检测成功但角点较少：请倾斜标定板或调整距离"
        return "检测成功"
    hints = []
    if blur_var < 80.0:
        hints.append("图像可能模糊，请减慢移动速度")
    if corner_count == 0:
        hints.append("未检测到 tag：检查标定板是否入画、yaml 尺寸是否与打印一致")
    else:
        hints.append("tag 不足：请展示更多标定板区域或改善光照")
    return "；".join(hints) if hints else "检测失败"


def draw_detection_overlay(image, success, observation=None, status_text=None, pose_info=None):
    vis = _to_bgr(image)
    if vis is None:
        return None

    if pose_info is not None:
        from kalibr_teaching.pose_guidance import draw_pose_guides_on_image
        vis = draw_pose_guides_on_image(vis, pose_info)

    if success and observation is not None:
        try:
            corners = observation.getCornersIdx()
        except Exception:
            corners = []
        for idx in corners:
            try:
                valid, pt = observation.imagePoint(idx)
            except Exception:
                continue
            if valid:
                cv2.circle(vis, (int(round(pt[0])), int(round(pt[1]))), 4, (255, 0, 0), 2)
        cv2.putText(
            vis, "OK", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 200, 0), 2)
    else:
        cv2.putText(
            vis,
            "Detection failed!",
            (40, 60),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.2,
            (0, 0, 255),
            3,
        )

    if status_text:
        cv2.putText(
            vis,
            status_text[:80],
            (20, vis.shape[0] - 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 140, 255),
            1,
        )
    return vis


def numpy_bgr_to_qimage(bgr):
    from PyQt5.QtGui import QImage
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    return QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
