"""Benchmark owned/authorized photographs; no bundled external photo datasets."""

import argparse
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.config import Settings  # noqa: E402
from app.processing import decode_upload  # noqa: E402
from app.diffusion import anime_hd  # noqa: E402
from app.ai_runtime import checked_assets  # noqa: E402
from app.schemas import load_styles  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="20 张授权照片的暖光日漫性能记录")
    parser.add_argument("photos", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    photos = sorted(
        p
        for p in args.photos.iterdir()
        if p.suffix.lower() in {".png", ".jpg", ".jpeg"}
    )
    if len(photos) < 20:
        parser.error("正式性能验收至少需要 20 张不同的授权照片")
    settings = Settings()
    preset = load_styles(settings.styles_file)["anime_hd"]
    checked_assets("advanced", settings.models_dir)
    parameters = preset.parameters.model_dump()
    records = []
    for index, photo in enumerate(photos):
        try:
            image, _, _ = decode_upload(
                photo.read_bytes(), settings.max_pixels, settings.max_edge
            )
            if index == 0:
                anime_hd(image, settings.models_dir)
            start = time.perf_counter()
            result = anime_hd(image, settings.models_dir)
            duration = time.perf_counter() - start
            assert result.size == image.size
            records.append(
                {
                    "sample": index + 1,
                    "size": image.size,
                    "seconds": duration,
                    "success": True,
                }
            )
        except Exception as error:
            records.append(
                {
                    "sample": index + 1,
                    "success": False,
                    "error_type": type(error).__name__,
                }
            )
    times = sorted(r["seconds"] for r in records if r["success"])
    p95 = (
        statistics.quantiles(times, n=100, method="inclusive")[94]
        if len(times) >= 2
        else None
    )
    result = {
        "platform": platform.platform(),
        "cpu": platform.processor(),
        "logical_cores": os.cpu_count(),
        "python": sys.version,
        "style_id": preset.id,
        "preset_version": preset.preset_version,
        "model_id": parameters["model_id"],
        "parameters": parameters,
        "samples": len(records),
        "success_rate": len(times) / len(records),
        "p95_seconds": p95,
        "records": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(f"Samples={len(records)} success={len(times)} P95={p95}")


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["CUDA_CACHE_DISABLE"] = "1"
    main()
