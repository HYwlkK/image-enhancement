"""Validated uploads and basic photo enhancement."""

import io
import warnings
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageOps, UnidentifiedImageError

from .errors import AppError

# Map all 65536 grayscale scan levels with rounding, before resizing. Direct
# Pillow I;16 -> RGB clips every value greater than 255 to white.
_GRAY16_TO_8 = ((np.arange(65536, dtype=np.uint32) + 128) // 257).astype(np.uint8)


def photo_rgb(image: Image.Image) -> Image.Image:
    if image.mode.startswith("I;16"):
        levels = np.asarray(image)
        gray = _GRAY16_TO_8[levels]
        if "transparency" in image.info:
            # The transparent sample must be matched at the original precision.
            gray[levels == image.info["transparency"]] = 255
        return Image.fromarray(gray).convert("RGB")
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        rgb = Image.new("RGB", rgba.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        return rgb
    return image.convert("RGB")


def decode_upload(data: bytes, max_pixels: int, max_edge: int):
    if not data:
        raise AppError(400, "INVALID_IMAGE", "图片为空，请重新选择 JPEG 或 PNG。")
    if not (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")):
        raise AppError(415, "UNSUPPORTED_MEDIA", "仅支持实际格式为 JPEG 或 PNG 的图片。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                if probe.format not in {"JPEG", "PNG"}:
                    raise AppError(415, "UNSUPPORTED_MEDIA", "仅支持 JPEG 或 PNG。")
                if probe.width * probe.height > max_pixels:
                    raise AppError(413, "IMAGE_TOO_LARGE", "图片超过 2000 万像素，请先缩小。")
                if getattr(probe, "n_frames", 1) != 1:
                    raise AppError(415, "UNSUPPORTED_MEDIA", "请上传静态 JPEG 或 PNG 图片。")
                probe.verify()
            with Image.open(io.BytesIO(data)) as decoded:
                decoded.load()
                image = ImageOps.exif_transpose(decoded)
                original = image.size
                transparent = "A" in image.getbands() or "transparency" in image.info
                image = photo_rgb(image)
                image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                # Construct fresh image to discard EXIF, ICC and text metadata.
                clean = Image.fromarray(np.array(image), "RGB")
                return clean, original, transparent
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise AppError(413, "IMAGE_TOO_LARGE", "图片像素过多，请先缩小。") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise AppError(400, "INVALID_IMAGE", "图片损坏或无法解码，请更换图片。") from None


def enhance(image: Image.Image, options: dict) -> Image.Image:
    """Brightness → contrast → sharpness; 1, 1, 0 is exactly neutral."""
    result = image.copy()
    if options["brightness"] != 1:
        result = ImageEnhance.Brightness(result).enhance(options["brightness"])
    if options["contrast"] != 1:
        result = ImageEnhance.Contrast(result).enhance(options["contrast"])
    if options["sharpness"] != 0:
        result = ImageEnhance.Sharpness(result).enhance(1 + options["sharpness"])
    return result


def enhance_file(source: str, target: str, options: dict):
    with Image.open(source) as input_image:
        image = enhance(photo_rgb(input_image), options)
    output = Path(target)
    partial = output.with_suffix(".partial")
    image.save(partial, format="PNG", compress_level=3)
    partial.replace(output)


def child_entry(source, target, options):
    # Parent observes exit code; do not print private filesystem paths or pixels.
    try:
        enhance_file(source, target, options)
    except Exception:
        raise SystemExit(1) from None
