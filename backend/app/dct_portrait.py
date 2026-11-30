"""DCT-Net group portraits. Both ONNX graphs use unbatched BGR values in 0–255."""

import cv2
import numpy as np
from PIL import Image

from .neural import checked_model_path, detect_faces, inference_session
from .portrait import face_transform

# DCT-Net's square 112px alignment at ratio 0.75, scaled into the working crop.
_REFERENCE = np.array(
    [
        [30.2946, 51.6963],
        [65.5318, 51.5014],
        [48.0252, 71.7366],
        [33.5493, 92.3655],
        [62.7299, 92.2041],
    ]
)
_HEAD_SIZE = 384
_TEMPLATE = ((_REFERENCE + [9, 1] - 56) * 0.75 + 56) * _HEAD_SIZE / 112


def render(session, rgb):
    bgr = np.ascontiguousarray(rgb[:, :, ::-1], dtype=np.float32)
    result = session.run(None, {session.get_inputs()[0].name: bgr})[0]
    if result.shape != rgb.shape or result.dtype != np.uint8:
        raise ValueError("DCT-Net 模型输出无效")
    return cv2.cvtColor(result, cv2.COLOR_BGR2RGB)


def scene_paint(rgb, maximum_edge, directory):
    height, width = rgb.shape[:2]
    scale = min(1, maximum_edge / max(width, height))
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    small = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA)
    padded = cv2.copyMakeBorder(small, 0, -h % 16, 0, -w % 16, cv2.BORDER_REFLECT_101)
    session = inference_session(str(checked_model_path("dct_background", directory)))
    scene = render(session, padded)[:h, :w]
    return cv2.resize(scene, (width, height), interpolation=cv2.INTER_CUBIC)


def group_faces(rgb, directory):
    if min(rgb.shape[:2]) < 20:
        return []
    return detect_faces(rgb, directory, threshold=0.72, limit=16)


def needs_protection(face, size):
    return face[14] < 0.82 or min(face[2:4]) < max(80, 0.10 * min(size))


def retain_face_details(painted, guide, faces):
    """Preserve distant and partially occluded faces inside a feathered ellipse."""
    height, width = painted.shape[:2]
    result = painted.copy()
    for face in faces:
        if not needs_protection(face, (width, height)):
            continue
        x, y, w, h = face[:4]
        left, top = max(0, int(x)), max(0, int(y))
        right, bottom = min(width, round(x + w)), min(height, round(y + h))
        if right <= left or bottom <= top:
            continue
        patch = result[top:bottom, left:right]
        delta = guide[top:bottom, left:right].astype(np.float32) - patch
        # Transfer feature contrast, matching broad tones to the surrounding illustration.
        detail = delta - 0.80 * cv2.GaussianBlur(delta, (0, 0), max(1, min(w, h) * 0.12))
        yy, xx = np.ogrid[top:bottom, left:right]
        radius = ((xx - x - 0.5 * w) / (0.5 * w)) ** 2 + ((yy - y - 0.45 * h) / (0.45 * h)) ** 2
        alpha = 0.94 * np.clip((1 - radius) * 2, 0, 1)
        patch[:] = np.uint8(np.clip(patch + alpha[:, :, None] * detail, 0, 255))
    return result


def warm_palette(rgb, painted):
    # Correct broad lighting without superimposing photographic pupils on drawn eyes.
    source = cv2.cvtColor(rgb.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    lab = cv2.cvtColor(painted.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    radius = max(1, min(rgb.shape[:2]) / 72)
    shift = cv2.GaussianBlur(source - lab, (0, 0), radius)
    lab += shift * np.float32([0.31, 0.52, 0.52])
    lab[:, :, 0] = np.clip(lab[:, :, 0] + 2, 0, 100)
    light = np.clip((lab[:, :, 0] - 8) / 38, 0, 1)
    lab[:, :, 1] += 1.6 * light
    lab[:, :, 2] += 8.5 * light
    return np.uint8(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB).clip(0, 1) * 255 + 0.5)


def paint_group(image, directory, faces):
    original = image.convert("RGB")
    rgb = np.asarray(original)
    cv2.setNumThreads(1)
    result = scene_paint(rgb, 960, directory)
    if faces:
        head = inference_session(str(checked_model_path("dct_anime", directory)))
        mask_bytes = checked_model_path("dct_mask", directory).read_bytes()
        mask = cv2.imdecode(np.frombuffer(mask_bytes, np.uint8), cv2.IMREAD_GRAYSCALE)
        mask = cv2.resize(mask, (_HEAD_SIZE, _HEAD_SIZE)).astype(np.float32) / 255
        for face in reversed(faces):
            if needs_protection(face, image.size):
                continue
            transform = face_transform(face, _TEMPLATE)
            if transform is None:
                continue
            crop = cv2.warpAffine(
                rgb, transform, (_HEAD_SIZE, _HEAD_SIZE), borderMode=cv2.BORDER_REFLECT_101
            )
            inverse = cv2.invertAffineTransform(transform)
            painted = cv2.warpAffine(render(head, crop), inverse, image.size)
            alpha = cv2.warpAffine(mask, inverse, image.size)[:, :, None]
            result = np.uint8(painted * alpha + result * (1 - alpha))
        result = retain_face_details(result, cv2.bilateralFilter(rgb, 5, 22, 5), faces)
    return Image.fromarray(warm_palette(rgb, result))
