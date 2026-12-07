"""Скриншот экрана — присылается в приложение картинкой."""

import base64
import io

import mss
from PIL import Image


def screenshot():
    with mss.mss() as sct:
        shot = sct.grab(sct.monitors[1])  # основной монитор
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    return {"text": "🖥 Вот что на экране.", "image_b64": base64.b64encode(buf.getvalue()).decode()}


TOOLS = [
    {"name": "screenshot",
     "description": "Сделать скриншот экрана и прислать его",
     "parameters": {"type": "object", "properties": {}}, "run": screenshot},
]
