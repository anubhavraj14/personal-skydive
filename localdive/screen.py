"""Screen capture, model-image sizing, and coordinate mapping."""

import subprocess
import tempfile
from typing import Tuple

import pyautogui
from PIL import Image

from . import config


def screen_size_points() -> Tuple[int, int]:
    """Logical screen size in points (not retina pixels)."""
    size = pyautogui.size()
    return int(size.width), int(size.height)


def model_image_size(screen_w_pt: int, screen_h_pt: int,
                     multiple: int = config.MULTIPLE_OF,
                     max_pixels: int = config.MAX_IMAGE_PIXELS) -> Tuple[int, int]:
    """Resize dims for the image sent to Qwen2.5-VL: both dims are multiples of
    28, area <= max_pixels, aspect preserved (rounded down)."""
    scale = (max_pixels / (screen_w_pt * screen_h_pt)) ** 0.5
    if scale > 1.0:
        scale = 1.0
    w = max(multiple, int(screen_w_pt * scale) // multiple * multiple)
    h = max(multiple, int(screen_h_pt * scale) // multiple * multiple)
    # If the floor made the area too small vs. allowed, try growing one dim.
    while w * h > max_pixels:
        if w / screen_w_pt > h / screen_h_pt:
            w -= multiple
        else:
            h -= multiple
    return w, h


def image_to_points(x: float, y: float, img_w: int, img_h: int,
                    screen_w_pt: int, screen_h_pt: int) -> Tuple[int, int]:
    """Map model-space pixel coords to screen points."""
    x, y = float(x), float(y)
    x_pt = x * screen_w_pt / img_w
    y_pt = y * screen_h_pt / img_h
    x_pt = min(max(x_pt, 0), screen_w_pt - 1)
    y_pt = min(max(y_pt, 0), screen_h_pt - 1)
    return int(round(x_pt)), int(round(y_pt))


def capture_screen(img_w: int, img_h: int) -> bytes:
    """Capture the main display and return PNG bytes resized to img_w x img_h."""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        path = tmp.name
    if subprocess.run(["screencapture", "-x", "-t", "png", path]).returncode != 0:
        raise RuntimeError("Screenshot failed - grant Screen Recording to your "
                           "terminal app, then restart the terminal.")
    with Image.open(path) as img:
        img = img.convert("RGB").resize((img_w, img_h), Image.LANCZOS)
        import io
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()


def load_image_resized(path: str, img_w: int, img_h: int) -> bytes:
    """Used by tests/tools: resize an existing image file to model space."""
    import io
    with Image.open(path) as img:
        img = img.convert("RGB").resize((img_w, img_h), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
