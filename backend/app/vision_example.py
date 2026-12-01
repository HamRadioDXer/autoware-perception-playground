"""Deterministic generated classroom data, explicitly never presented as road validation."""
import io
import random
import zipfile
from PIL import Image, ImageDraw


def create_example(folder, count=60):
    rng = random.Random(42)
    path = folder / "generated-teaching-cones.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.yaml", "names:\n  0: teaching_cone\n")
        archive.writestr("README.txt", "Deterministic generated teaching examples. Not real photographs; not evidence of real-world generalization.")
        for i in range(count):
            w, h = 480, 320
            image = Image.new("RGB", (w, h), (rng.randrange(30, 170), rng.randrange(30, 170), rng.randrange(30, 170)))
            draw = ImageDraw.Draw(image)
            for _ in range(30):
                x, y = rng.randrange(w), rng.randrange(h)
                draw.rectangle((x, y, x+rng.randrange(10, 90), y+rng.randrange(10, 60)), fill=tuple(rng.randrange(40, 190) for _ in range(3)))
            bw, bh = rng.randrange(36, 100), rng.randrange(55, 150)
            x, y = rng.randrange(8, w-bw-8), rng.randrange(8, h-bh-8)
            draw.polygon([(x+bw//2, y), (x+bw, y+bh), (x, y+bh)], fill=(245, rng.randrange(80, 150), 20))
            draw.polygon([(x+bw*.3, y+bh*.6), (x+bw*.7, y+bh*.6), (x+bw*.8, y+bh*.8), (x+bw*.2, y+bh*.8)], fill=(245, 245, 235))
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            archive.writestr(f"images/sample-{i:03d}.png", stream.getvalue())
            archive.writestr(f"labels/sample-{i:03d}.txt", f"0 {(x+bw/2)/w} {(y+bh/2)/h} {bw/w} {bh/h}\n")
    return path
