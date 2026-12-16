"""Conservative, tiled Real-ESRGAN x2 photo restoration without face redrawing."""

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from .ai_runtime import advanced_catalog, checked_assets


@lru_cache(maxsize=1)
def restoration_model(directory):
    import torch
    from safetensors.torch import load_file

    from .rrdbnet import RRDBNet

    root = checked_assets("restoration", directory)
    definition = advanced_catalog()["models"]["realesrgan_x2"]
    torch.set_num_threads(4)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = RRDBNet()
    model.load_state_dict(load_file(str(root / definition["checkpoint"])), strict=True)
    model.eval().to(device)
    # float32 avoids overflow in the repeated dense residual blocks.
    return model, device


def tiled_upscale(rgb, model, device, tile=256, overlap=32):
    """Even-aligned tiles and context prevent pixel-unshuffle shifts at tile boundaries."""
    import torch

    height, width = rgb.shape[:2]
    padded = cv2.copyMakeBorder(rgb, 0, height % 2, 0, width % 2, cv2.BORDER_REPLICATE)
    padded_h, padded_w = padded.shape[:2]
    output = np.empty((padded_h * 2, padded_w * 2, 3), dtype=np.uint8)
    with torch.inference_mode():
        for y in range(0, padded_h, tile):
            for x in range(0, padded_w, tile):
                x_end, y_end = min(x + tile, padded_w), min(y + tile, padded_h)
                left, top = max(0, x - overlap), max(0, y - overlap)
                right, bottom = min(padded_w, x_end + overlap), min(padded_h, y_end + overlap)
                crop = np.ascontiguousarray(padded[top:bottom, left:right].transpose(2, 0, 1))
                tensor = (
                    torch.from_numpy(crop).unsqueeze(0).to(device=device, dtype=torch.float32) / 255
                )
                prediction = model(tensor)
                if not torch.isfinite(prediction).all():
                    raise ValueError("清晰化模型产生了无效像素")
                result = prediction[0].clamp(0, 1).permute(1, 2, 0).cpu().numpy()
                result = np.rint(result * 255).astype(np.uint8)
                output[y * 2 : y_end * 2, x * 2 : x_end * 2] = result[
                    (y - top) * 2 : (y_end - top) * 2, (x - left) * 2 : (x_end - left) * 2
                ]
    return output[: height * 2, : width * 2]


def prepare_photo(rgb, luma, strength="standard"):
    # Estimate noise from a high-pass response that cancels flat and sloping regions.
    kernel = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.int16)
    high_pass = cv2.filter2D(luma, cv2.CV_16S, kernel)
    noise = float(np.median(np.abs(high_pass))) / (6 * 0.6745)
    gain = {"light": 0.68, "standard": 1.0, "strong": 1.22}[strength]
    denoising = float(np.clip(noise * 0.85 * gain, 0.6, 7))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    clean = cv2.cvtColor(
        cv2.fastNlMeansDenoisingColored(bgr, None, denoising, max(2, denoising), 7, 21),
        cv2.COLOR_BGR2RGB,
    )
    observed = cv2.cvtColor(clean, cv2.COLOR_RGB2GRAY).astype(np.float32)
    observed = cv2.GaussianBlur(observed, (0, 0), 0.45)
    window = np.ones((5, 5), np.uint8)
    lower = cv2.erode(observed, window)
    upper = cv2.dilate(observed, window)
    # Invert a mild blur. Stop corrections at local extrema to avoid bright edge halos.
    estimate = observed.copy()
    threshold = max(0.85, noise)
    for _ in range({"light": 1, "standard": 3, "strong": 4}[strength]):
        residual = observed - cv2.GaussianBlur(estimate, (0, 0), 1.25)
        step = np.sign(residual) * np.maximum(np.abs(residual) - threshold, 0)
        estimate = np.clip(estimate + 0.8 * step, lower, upper)
    correction = np.rint(np.clip(estimate - observed, -12, 12)).astype(np.int16)
    return np.clip(clean + correction[:, :, None], 0, 255).astype(np.uint8)


def restore_contrast(result, source_luma):
    low, high = np.percentile(source_luma, [1, 99])
    span = high - low
    # Limit contrast expansion on already punchy, nearly uniform, or very dark inputs.
    strength = (
        np.clip((222 - span) / 48, 0, 1)
        * np.clip((span - 40) / 60, 0, 1)
        * np.clip((high - 98) / 64, 0, 1)
    )
    if strength == 0:
        return result
    levels = np.arange(256, dtype=np.float32)
    sigmoid = 1 / (1 + np.exp(-5 * (levels / 255 - 0.45)))
    curve = 255 * (sigmoid - sigmoid[0]) / (sigmoid[-1] - sigmoid[0])
    luma = cv2.cvtColor(result, cv2.COLOR_RGB2GRAY)
    tone = cv2.LUT(luma, (curve - levels).astype(np.float32))
    # Modest local contrast separates dark fur and facial features within the same shadow.
    local = luma.astype(np.float32) - cv2.GaussianBlur(luma, (0, 0), 7)
    correction = np.rint(strength * (tone + np.clip(0.18 * local, -4.5, 4.5))).astype(np.int16)
    return np.clip(result + correction[:, :, None], 0, 255).astype(np.uint8)


def restore_photo(image: Image.Image, directory, *, strength="standard"):
    model, device = restoration_model(directory)
    rgb = np.array(image.convert("RGB"))
    cv2.setNumThreads(1)
    luma = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    prepared = prepare_photo(rgb, luma, strength)
    result = tiled_upscale(prepared, model, device)
    restored = restore_contrast(result, luma)
    if strength == "light":
        reference = cv2.resize(
            rgb, (restored.shape[1], restored.shape[0]), interpolation=cv2.INTER_CUBIC
        )
        restored = cv2.addWeighted(restored, 0.72, reference, 0.28, 0)
    return Image.fromarray(restored)
