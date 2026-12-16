"""Local SDXL anime image editing constrained by the original photograph's contours."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .ai_runtime import MODEL_ROOT, advanced_catalog
from .dct_portrait import group_faces, needs_protection, paint_group, retain_face_details


@lru_cache(maxsize=1)
def pipeline(directory):
    import torch
    from diffusers import (
        ControlNetModel,
        DPMSolverMultistepScheduler,
        StableDiffusionXLControlNetImg2ImgPipeline,
    )

    if not torch.cuda.is_available():
        raise ValueError("高清动漫引擎需要 NVIDIA GPU，请使用快速动漫风格。")
    torch.set_num_threads(4)
    definition = advanced_catalog()["models"]["sdxl_anime"]
    root = Path(directory)
    control = ControlNetModel.from_pretrained(
        root / definition["controlnet"],
        torch_dtype=torch.float16,
        variant="fp16",
        use_safetensors=True,
        local_files_only=True,
    )
    result = StableDiffusionXLControlNetImg2ImgPipeline.from_single_file(
        root / definition["checkpoint"],
        config=str(root / definition["config"]),
        controlnet=control,
        torch_dtype=torch.float16,
        use_safetensors=True,
        local_files_only=True,
        add_watermarker=False,
    )
    result.scheduler = DPMSolverMultistepScheduler.from_config(
        result.scheduler.config,
        algorithm_type="dpmsolver++",
        use_karras_sigmas=True,
    )
    # Whole-model transfers can spill into shared memory when dedicated VRAM is busy.
    free_vram, _ = torch.cuda.mem_get_info()
    if free_vram < 6400 * 1024**2:
        result.enable_sequential_cpu_offload()
    else:
        result.enable_model_cpu_offload()
    result.enable_vae_tiling()
    result.enable_vae_slicing()
    result.set_progress_bar_config(disable=True)
    return result


def working_image(image):
    """Use bounded SDXL dimensions, preserving aspect ratio with removable padding."""
    width, height = image.size
    scale = min(1024 / max(width, height), (786432 / (width * height)) ** 0.5)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    resized = np.array(image.resize(size, Image.Resampling.LANCZOS))
    padded_w = max(512, ((size[0] + 63) // 64) * 64)
    padded_h = max(512, ((size[1] + 63) // 64) * 64)
    left, top = (padded_w - size[0]) // 2, (padded_h - size[1]) // 2
    padded = cv2.copyMakeBorder(
        resized,
        top,
        padded_h - size[1] - top,
        left,
        padded_w - size[0] - left,
        cv2.BORDER_REFLECT_101,
    )
    return Image.fromarray(padded), (left, top, *size)


def warm_light(painted, source, faces):
    lab = cv2.cvtColor(painted.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    lightness = lab[:, :, 0]
    height, width = lightness.shape
    yy, xx = np.ogrid[0 : 1 : complex(0, height), 0 : 1 : complex(0, width)]
    glow = np.exp(-(((xx - 0.09) / 0.97) ** 2) - ((yy - 0.07) / 0.81) ** 2).astype(np.float32)
    bright = np.clip((lightness - 7) / 68, 0, 1)
    highlight = np.clip((lightness - 54) / 38, 0, 1)
    lightness[:] = np.clip(
        lightness + 0.7 * (highlight * (3 + 10 * glow) - 1.4 * (1 - bright)), 0, 100
    )
    lab[:, :, 1] += 0.7 * bright * (0.5 + 2 * glow)
    lab[:, :, 2] += 0.7 * bright * (2 + 9 * glow)

    # Bring back soft highlights only where the source supports a hair strand.
    hair = np.zeros((height, width), np.float32)
    eyes = np.zeros_like(hair)
    for face in faces:
        if needs_protection(face, (width, height)):
            continue
        x, y, w, h = face[:4]
        center = (round(x + 0.52 * w), round(y + 0.04 * h))
        cv2.ellipse(hair, center, (round(0.60 * w), round(0.40 * h)), 0, 0, 360, 1, -1)
        for ex, ey in face[4:8].reshape(2, 2):
            axes = (max(1, round(0.043 * w)), max(1, round(0.028 * w)))
            cv2.ellipse(eyes, (round(ex), round(ey)), axes, 0, 0, 360, 1, -1)
    sigma = width / 1280
    source_luma = cv2.cvtColor(source.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)[:, :, 0]
    strands = cv2.GaussianBlur(source_luma, (0, 0), max(0.5, 1.15 * sigma))
    strands -= cv2.GaussianBlur(source_luma, (0, 0), max(0.5, 3.4 * sigma))
    dark = np.clip((42 - lightness) / 20, 0, 1) * np.clip((lightness - 10) / 11, 0, 1)
    hair = cv2.GaussianBlur(hair, (0, 0), max(0.5, 10 * sigma))
    lightness[:] = np.minimum(
        100,
        lightness + 0.7 * hair * dark * np.clip((strands - 0.6) * 2.1, 0, 6) * (0.5 + 0.5 * glow),
    )
    # Restrain color casts in dark pupils without changing the rim or the eye shape.
    eyes = cv2.GaussianBlur(eyes, (0, 0), max(0.5, 4 * sigma))
    lab[:, :, 1:] *= 1 - (0.28 * eyes * np.clip((54 - lightness) / 25, 0, 1))[:, :, None]
    return np.uint8(np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB) * 255 + 0.5, 0, 255))


def anime_hd(image, directory=None, *, strength="natural"):
    import torch

    root = directory or MODEL_ROOT
    source = np.asarray(image)
    faces = group_faces(source, root)
    preliminary = paint_group(image, root, faces)
    reference, bounds = working_image(image)
    initial, _ = working_image(preliminary)
    original_gray = cv2.cvtColor(np.asarray(reference), cv2.COLOR_RGB2GRAY)
    painted_gray = cv2.cvtColor(np.asarray(initial), cv2.COLOR_RGB2GRAY)
    guide = np.uint8(0.76 * painted_gray + 0.24 * original_gray)
    lines = cv2.Canny(cv2.bilateralFilter(guide, 7, 32, 23), 36, 103)
    control = Image.fromarray(cv2.cvtColor(lines, cv2.COLOR_GRAY2RGB))

    subject = "group selfie, " if len(faces) > 1 else "portrait, " if faces else ""
    identity = (
        "preserve facial features, expression, gaze and existing accessories, " if faces else ""
    )
    prompt = (
        f"anime screencap, {subject}{identity}fine ink lines, rich cel shading, golden rim light, "
        "clear hair strand highlights, soft peach skin, hand painted background, original clothes, high score"
    )
    negative = (
        "photograph, photorealistic, anime doll, huge eyes, pale cold light, blank eyes, "
        "bright colored irises, wrinkles, shiny plastic, duplicated eyes, warped glasses, "
        "flat lighting, dark image, distorted mouth, extra person, text, watermark, low quality"
    )
    generated = pipeline(str(root))(
        prompt=prompt,
        negative_prompt=negative,
        image=initial,
        control_image=control,
        strength={"gentle": 0.46, "natural": 0.62, "vivid": 0.72}[strength],
        controlnet_conditioning_scale=0.70,
        control_guidance_end=0.93,
        guidance_scale=5.8,
        num_inference_steps=30,
        generator=torch.Generator(device="cpu").manual_seed(20261123),
        width=initial.width,
        height=initial.height,
    ).images[0]
    left, top, width, height = bounds
    generated = generated.crop((left, top, left + width, top + height)).resize(
        image.size, Image.Resampling.LANCZOS
    )
    protected = retain_face_details(np.asarray(generated), np.asarray(preliminary), faces)
    return Image.fromarray(warm_light(protected, source, faces))
