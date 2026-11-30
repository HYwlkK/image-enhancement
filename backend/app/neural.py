"""Verified DCT-Net assets and YuNet face detection."""

import hashlib
import importlib.util
import json
import os
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .model_paths import MODEL_METADATA_ROOT, MODEL_ROOT

MODEL_DIR = MODEL_ROOT


@lru_cache(maxsize=1)
def model_manifest():
    return json.loads((MODEL_METADATA_ROOT / "manifest.json").read_text("utf-8"))


def checked_model_path(model_id: str, directory: Path | None = None) -> Path:
    definition = model_manifest().get(model_id)
    if definition is None:
        raise ValueError("未知模型")
    root = (directory or MODEL_DIR).resolve()
    path = (root / definition["filename"]).resolve()
    if path.parent != root or not path.is_file():
        raise ValueError("模型文件缺失")
    signature = (str(path), path.stat().st_mtime_ns, path.stat().st_size, definition["sha256"])
    if not verified_signature(*signature):
        raise ValueError("模型校验失败")
    return path


@lru_cache(maxsize=16)
def verified_signature(path: str, modified: int, size: int, expected: str) -> bool:
    del modified, size
    with Path(path).open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return digest == expected


def model_ready(model_id: str, directory: Path | None = None) -> bool:
    if importlib.util.find_spec("onnxruntime") is None:
        return False
    try:
        checked_model_path(model_id, directory)
        for dependency in model_manifest()[model_id].get("dependencies", []):
            checked_model_path(dependency, directory)
        return True
    except (OSError, ValueError):
        return False


@lru_cache(maxsize=3)
def inference_session(path: str):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])


def detect_faces(rgb: np.ndarray, directory: Path | None = None, *, threshold=0.8, limit=6):
    path = checked_model_path("yunet", directory)
    # Load from bytes: OpenCV path loaders can fail on Windows Chinese directories.
    model_bytes = np.frombuffer(path.read_bytes(), dtype=np.uint8)
    detector = cv2.FaceDetectorYN.create(
        "onnx", model_bytes, np.empty(0, dtype=np.uint8), (640, 640), threshold, 0.3, 5000
    )
    scale = min(1, 960 / max(rgb.shape[:2]))
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    detector.setInputSize((small.shape[1], small.shape[0]))
    _, faces = detector.detect(cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
    if faces is None:
        return []
    faces[:, :14] /= scale
    return sorted(faces, key=lambda face: face[2] * face[3], reverse=True)[:limit]
