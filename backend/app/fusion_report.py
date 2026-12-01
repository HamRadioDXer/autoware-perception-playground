"""Freeze representative images with actual detections/tracks in the submission."""
import base64
import io
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def representatives(snapshot):
    result=[];frames=snapshot["frames"]
    font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",18)
    for index in sorted({len(frames)//4,len(frames)//2,3*len(frames)//4}):
        f=json.loads(Path(frames[index]["path"]).read_text())
        image=Image.open(f["resources"]["image"]).convert("RGB");draw=ImageDraw.Draw(image)
        for detection in f["detections"]:
            draw.rectangle(detection["bbox"],outline="#45d4ff",width=2)
        for track in f["tracks"]:
            roi=track.get("roi")
            if roi:
                draw.rectangle(roi,outline="#64efae",width=3)
                draw.text((roi[0],max(0,roi[1]-22)),f"{track['id']} {track['speed_mps']:.1f} m/s",font=font,fill="#64efae",stroke_width=1,stroke_fill="#162536")
        buffer=io.BytesIO();image.save(buffer,format="JPEG",quality=82)
        result.append({"frame_id":f["frame_id"],"image":"data:image/jpeg;base64,"+base64.b64encode(buffer.getvalue()).decode(),
            "caption":f"{len(f['detections'])} 个图像检测；{len(f['fused'])} 个融合保留目标；{len(f['tracks'])} 个跟踪目标。蓝色为图像框，绿色为跟踪框投影；速度来自本次原生跟踪结果。"})
    return result
