"""Verify bundled model assets; download only absent assets, never delete/replace files."""

import hashlib
import urllib.request
from pathlib import Path

from .neural import MODEL_DIR, checked_model_path, model_manifest


def ensure_models(directory: Path = MODEL_DIR):
    directory.mkdir(parents=True, exist_ok=True)
    for model_id, definition in model_manifest().items():
        path = directory / definition["filename"]
        if not path.exists():
            request = urllib.request.Request(
                definition["source"], headers={"User-Agent": "Manxiang/2.0"}
            )
            with urllib.request.urlopen(request, timeout=90) as response:
                content = response.read(definition["bytes"] + 1)
            if (
                len(content) != definition["bytes"]
                or hashlib.sha256(content).hexdigest() != definition["sha256"]
            ):
                raise ValueError("下载的模型未通过校验，请稍后重试。")
            # Exclusive creation protects existing user files, including corrupt assets.
            with path.open("xb") as handle:
                handle.write(content)
        checked_model_path(model_id, directory)
        print(f"模型已就绪：{model_id}")


if __name__ == "__main__":
    ensure_models()
