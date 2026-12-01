"""Full-bag target detection scan for teaching (records success and failure frames)."""

import json
import os

import cv2

import kalibr_common as kc
import kalibr_camera_calibration as kcc
import aslam_cv_backend as acvb

from kalibr_teaching.overlay_draw import blur_score, draw_detection_overlay, failure_hint
from kalibr_teaching.pose_guidance import classify_pose_from_observation

CAMERA_MODELS = {
    "pinhole-radtan": acvb.DistortedPinhole,
    "pinhole-equi": acvb.EquidistantPinhole,
    "pinhole-fov": acvb.FovPinhole,
    "omni-none": acvb.Omni,
    "omni-radtan": acvb.DistortedOmni,
    "eucm-none": acvb.ExtendedUnified,
    "ds-none": acvb.DoubleSphere,
}


def build_camera_and_detector(bag_path, topic, target_yaml, model_name="pinhole-radtan", bag_freq=None):
    if model_name not in CAMERA_MODELS:
        raise ValueError(f"Unknown model: {model_name}")
    target_config = kc.CalibrationTargetParameters(target_yaml)
    dataset = kc.BagImageDatasetReader(bag_path, topic, bag_freq=bag_freq)
    camera_model = CAMERA_MODELS[model_name]
    cam = kcc.CameraGeometry(camera_model, target_config, dataset, verbose=False)
    return cam, dataset, cam.ctarget.detector


def inspect_frame(detector, timestamp, image):
    success, observation = detector.findTargetNoTransformation(timestamp, image)
    corner_count = 0
    if success and observation is not None:
        try:
            corner_count = len(observation.getCornersIdx())
        except Exception:
            corner_count = 0
    blur_var = blur_score(image)
    hint = failure_hint(success, corner_count, blur_var)
    h, w = image.shape[:2]
    pose_info = classify_pose_from_observation(
        observation if success else None, w, h
    )
    overlay = draw_detection_overlay(
        image,
        success,
        observation if success else None,
        f"corners={corner_count}",
        pose_info=pose_info,
    )
    return {
        "success": bool(success),
        "corner_count": corner_count,
        "blur_var": blur_var,
        "hint": hint,
        "timestamp": float(timestamp.toSec()) if hasattr(timestamp, "toSec") else 0.0,
        "overlay_bgr": overlay,
        "observation": observation if success else None,
        "pose_info": pose_info,
        "pose_summary": pose_info.get("summary", ""),
    }


def run_inspection(
    bag_path,
    topic,
    target_yaml,
    session_dir,
    model_name="pinhole-radtan",
    bag_freq=None,
    max_frames=None,
    sample_every=1,
    progress_callback=None,
    frame_callback=None,
):
    os.makedirs(session_dir, exist_ok=True)
    frames_dir = os.path.join(session_dir, "frames")
    os.makedirs(frames_dir, exist_ok=True)

    cam, dataset, detector = build_camera_and_detector(
        bag_path, topic, target_yaml, model_name=model_name, bag_freq=bag_freq
    )
    total = dataset.numImages()
    records = []
    processed = 0
    saved = 0

    for idx, (timestamp, image) in enumerate(dataset.readDataset()):
        if sample_every > 1 and (idx % sample_every) != 0:
            continue
        if max_frames is not None and saved >= max_frames:
            break

        result = inspect_frame(detector, timestamp, image)
        status = "ok" if result["success"] else "fail"
        img_path = os.path.join(frames_dir, f"{idx:05d}_{status}.jpg")
        if result["overlay_bgr"] is not None:
            cv2.imwrite(img_path, result["overlay_bgr"], [int(cv2.IMWRITE_JPEG_QUALITY), 85])

        record = {
            "idx": idx,
            "timestamp": result["timestamp"],
            "success": result["success"],
            "corner_count": result["corner_count"],
            "blur_var": result["blur_var"],
            "hint": result["hint"],
            "image_path": img_path,
            "pose_summary": result.get("pose_summary", ""),
            "pose_info": result.get("pose_info", {}),
        }
        records.append(record)
        saved += 1
        processed += 1

        if frame_callback:
            frame_callback(record, result["overlay_bgr"])
        if progress_callback:
            progress_callback(processed, total, record)

    success_count = sum(1 for r in records if r["success"])
    summary = {
        "bag_path": os.path.abspath(bag_path),
        "topic": topic,
        "target_yaml": os.path.abspath(target_yaml),
        "total_images_in_reader": total,
        "processed_frames": len(records),
        "success_count": success_count,
        "failure_count": len(records) - success_count,
        "success_rate": (success_count / len(records)) if records else 0.0,
        "records": records,
    }
    json_path = os.path.join(session_dir, "inspection_report.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    return summary

