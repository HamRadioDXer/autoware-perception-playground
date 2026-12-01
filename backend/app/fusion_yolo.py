"""Persistent YOLO child in the pinned Ultralytics environment. JSON lines only.

The parent supplies trusted, hash-verified paths. This is not an HTTP endpoint.
"""
import contextlib
import platform
import json
import sys
import time


def main():
    with contextlib.redirect_stdout(sys.stderr):
        import torch
        import ultralytics
        import torchvision
        from ultralytics import YOLO
        torch.set_num_threads(2)
        torch.manual_seed(42)
        model = YOLO(sys.argv[1])
        # Keep weights on GPU for the entire continuous job.
        model.to("cuda:0")
    print(json.dumps({"ok": True, "ready": True, "ultralytics": ultralytics.__version__, "torch": torch.__version__, "torchvision": torchvision.__version__, "architecture": platform.machine(), "cuda": torch.version.cuda, "gpu": torch.cuda.get_device_name(0)}), flush=True)
    mapping = {"car": "CAR", "person": "PEDESTRIAN", "truck": "TRUCK", "bus": "BUS", "bicycle": "BICYCLE", "motorcycle": "MOTORCYCLE"}
    for line in sys.stdin:
        try:
            request = json.loads(line)
            started = time.perf_counter()
            with contextlib.redirect_stdout(sys.stderr):
                result = model.predict(request["image"], conf=request["confidence"], iou=request["nms_iou"], imgsz=640, device=0, verbose=False, max_det=300)[0]
            boxes = []
            for index, b in enumerate(result.boxes):
                name = model.names[int(b.cls.item())]
                boxes.append({"id": f"image-{index}", "label": mapping.get(name, "OTHER"), "source_class": name,
                              "bbox": b.xyxy[0].tolist(), "confidence": float(b.conf.item())})
            print(json.dumps({"ok": True, "result": {"detections": boxes, "inference_ms": (time.perf_counter()-started)*1000}}), flush=True)
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}), flush=True)


if __name__ == "__main__": main()
