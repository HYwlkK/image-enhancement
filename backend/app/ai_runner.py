"""Isolated AI worker; no model downloads or external photo transmission at inference time."""

import argparse
import json
import os
from pathlib import Path


def main():
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["CUDA_CACHE_DISABLE"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    from PIL import Image

    from .processing import enhance, photo_rgb

    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--engine", choices=["sdxl_anime", "restoration"], required=True)
    parser.add_argument("--options", default="{}")
    parser.add_argument("--mode", default="anime")
    parser.add_argument(
        "--anime-strength", choices=("gentle", "natural", "vivid"), default="natural"
    )
    parser.add_argument(
        "--restoration-strength", choices=("light", "standard", "strong"), default="standard"
    )
    parser.add_argument("--models", required=True, type=Path)
    args = parser.parse_args()
    with Image.open(args.source) as decoded:
        image = photo_rgb(decoded)
    if args.engine == "restoration":
        from .restoration import restore_photo

        result = restore_photo(image, args.models, strength=args.restoration_strength)
    else:
        from .diffusion import anime_hd

        if args.mode == "combined":
            image = enhance(image, json.loads(args.options))
        result = anime_hd(image, args.models, strength=args.anime_strength)
    partial = args.target.with_suffix(".partial")
    result.save(partial, format="PNG", compress_level=3)
    partial.replace(args.target)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Do not expose private image paths in service output.
        print("AI engine failed: " + type(error).__name__, flush=True)
        raise SystemExit(1) from None
