"""A small cover image from the Windows user's wallpaper (never a screen capture)."""
import base64
import ctypes
from functools import lru_cache
import io
from pathlib import Path

from PIL import Image, ImageOps


@lru_cache(maxsize=2)
def _thumbnail(path, modified):
    with Image.open(path) as image:
        image.thumbnail((384, 216))
        cover = ImageOps.exif_transpose(image).convert("RGB")
        for quality in (70, 48, 30):
            stream = io.BytesIO()
            cover.save(stream, "JPEG", quality=quality)
            if stream.tell() <= 24000:
                return base64.b64encode(stream.getvalue()).decode("ascii")
    return ""


def wallpaper():
    buf = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.user32.SystemParametersInfoW(0x73, len(buf), buf, 0) and buf.value:
        try:
            path = Path(buf.value)
            return _thumbnail(str(path), path.stat().st_mtime_ns)
        except (ValueError, OSError, Image.DecompressionBombError):
            pass
    return ""
