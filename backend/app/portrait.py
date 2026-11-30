"""Least-squares alignment of facial landmarks."""

import numpy as np


def face_transform(face, template):
    """Least-squares similarity transform: rotate and uniformly scale, without face stretching."""
    points = np.asarray(face[4:14], dtype=np.float64).reshape(5, 2)
    if not np.isfinite(points).all() or min(face[2:4]) <= 0:
        return None
    center = points.mean(axis=0)
    target_center = template.mean(axis=0)
    centered = points - center
    target = template - target_center
    variance = np.sum(centered * centered) / len(points)
    if variance < 1:
        return None
    covariance = target.T @ centered / len(points)
    u, singular, vt = np.linalg.svd(covariance)
    orientation = np.diag([1.0, np.sign(np.linalg.det(u @ vt))])
    rotation = u @ orientation @ vt
    scale = np.sum(singular * np.diag(orientation)) / variance
    if not np.isfinite(scale) or scale <= 0:
        return None
    linear = rotation * scale
    return np.column_stack((linear, target_center - linear @ center)).astype(np.float32)
