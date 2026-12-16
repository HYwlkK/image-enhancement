"""Availability and integrity checks for the separately installed GPU/AI runtime."""

import hashlib
import json
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from .model_paths import MODEL_METADATA_ROOT, MODEL_ROOT

ROOT = Path(__file__).resolve().parents[2]


def ai_python():
    return ROOT / ".venv-ai" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


@lru_cache(maxsize=1)
def advanced_catalog():
    return json.loads((MODEL_METADATA_ROOT / "advanced-manifest.json").read_text("utf-8"))


# The image and video catalogs share this process-local cache. Keep both sets
# resident across mode switches. Metadata and digest remain part of each key.
@lru_cache(maxsize=256)
def valid_file(path, modified, size, expected):
    del modified, size
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def checked_assets(group, directory=None):
    root = (directory or MODEL_ROOT).resolve()
    assets = [asset for asset in advanced_catalog()["assets"] if asset["group"] == group]
    if not assets:
        raise ValueError("该 AI 模型尚未配置")
    for asset in assets:
        path = (root / asset["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("AI 模型尚未准备好")
        stat = path.stat()
        if stat.st_size != asset["bytes"] or not valid_file(
            str(path), stat.st_mtime_ns, stat.st_size, asset["sha256"]
        ):
            raise ValueError("AI 模型校验失败")
    return root


@lru_cache(maxsize=1)
def cuda_available():
    executable = shutil.which("nvidia-smi")
    if not executable:
        return False
    try:
        result = subprocess.run(
            [executable, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return result.returncode == 0 and any(
            int(value.strip()) >= 7500 for value in result.stdout.splitlines()
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def ai_ready(group="advanced", directory=None):
    if not ai_python().is_file() or (group == "advanced" and not cuda_available()):
        return False
    try:
        checked_assets(group, directory)
        return True
    except (OSError, ValueError):
        return False
