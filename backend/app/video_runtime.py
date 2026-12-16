"""Readiness and integrity checks without importing the video model into the API."""

import hashlib
import json
import os
from functools import lru_cache

from .ai_runtime import valid_file
from .model_paths import MODEL_METADATA_ROOT, MODEL_ROOT, REPOSITORY_ROOT

VIDEO_PRESETS = [
    {"id": preset, "name": name, "description": description, "version": "2.1.0"}
    for preset, name, description in (
        ("revive", "老照片复活", "自然眨眼，慢慢露出微笑，再轻轻点头。"),
        ("glance", "回眸一笑", "视线移向一侧，轻轻转头，再回望镜头微笑。"),
        ("blink", "自然眨眼", "轻柔地闭眼再睁开，保留原有神态。"),
        ("smile", "轻柔微笑", "嘴角缓缓上扬，配合自然眨眼。"),
        ("turn", "轻微转头", "小幅转头，再回到原来的姿态。"),
    )
]


def video_python():
    return (
        REPOSITORY_ROOT
        / ".venv-video"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )


@lru_cache(maxsize=1)
def video_catalog():
    return json.loads((MODEL_METADATA_ROOT / "video-manifest.json").read_text("utf-8"))


def checked_video_assets(directory=None):
    root = (directory or MODEL_ROOT).resolve()
    assets = video_catalog()["assets"]
    if not assets:
        raise ValueError("动态视频模型尚未配置")
    for asset in assets:
        path = (root / asset["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("动态视频模型尚未安装，请运行 scripts/setup_video.ps1。")
        stat = path.stat()
        if stat.st_size != asset["bytes"] or not valid_file(
            str(path), stat.st_mtime_ns, stat.st_size, asset["sha256"]
        ):
            raise ValueError("动态视频模型校验失败，现有文件已保留。")
    return root


def video_ready(directory=None):
    if not video_python().is_file():
        return False
    try:
        marker = video_python().parents[1] / "manxiang-video-ready.json"
        ready = json.loads(marker.read_text("utf-8-sig"))
        if not ready.get("ready") or not ready.get("cuda_available"):
            return False
        requirements = REPOSITORY_ROOT / "backend/requirements-video.txt"
        digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
        if ready.get("requirements_sha256", "").lower() != digest:
            return False
        manifest = MODEL_METADATA_ROOT / "video-manifest.json"
        if (
            ready.get("manifest_sha256", "").lower()
            != hashlib.sha256(manifest.read_bytes()).hexdigest()
        ):
            return False
        checked_video_assets(directory)
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False
