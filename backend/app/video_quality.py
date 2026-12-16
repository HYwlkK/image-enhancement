"""Check the rendered facial motion on the encoded frames, in face-relative units."""

import cv2
import numpy as np

from .video_motion import blink_times

_POSE_PHASES = (0.24, 0.39, 0.49, 0.61, 0.735)
_RECOVERY_PHASE = 0.90


def eye_ratios(points):
    openings = np.linalg.norm(points[[6, 30]] - points[[18, 42]], axis=1)
    widths = np.linalg.norm(points[[0, 24]] - points[[12, 36]], axis=1)
    return openings / np.maximum(widths, 1e-6)


def _features(points):
    left, right = (points[[0, 24]] + points[[12, 36]]) / 2
    span = max(float(np.linalg.norm(left - right)), 1e-6)
    mouth = np.linalg.norm(points[48] - points[66]) / span
    return (left + right) / 2, span, float(mouth)


def sample_indices(preset, duration):
    last = duration * 25 - 1
    peaks = [round(t * last) for t in blink_times(preset, duration)]
    blink_neighbours = [peak + offset for peak in peaks for offset in (-2, 2)]
    poses = [round(t * last) for t in _POSE_PHASES]
    timeline = range(0, last + 1, 5)
    return {0, last, round(_RECOVERY_PHASE * last), *peaks, *blink_neighbours, *poses, *timeline}


def measure_motion(samples, preset, duration):
    last = duration * 25 - 1
    start = samples[0]
    base = np.maximum(eye_ratios(start), 0.02)
    # Both eyes must close in the same frame. A wink or a one-frame shift
    # elsewhere in the image must not count as a successful blink.
    closed = min(
        float(np.max(eye_ratios(samples[round(t * last)]) / base))
        for t in blink_times(preset, duration)
    )
    # The last frame is a copy of the source. Check a generated frame as well.
    reopened = min(
        float(np.min(eye_ratios(samples[index]) / base))
        for index in (round(_RECOVERY_PHASE * last), last)
    )
    origin, span, width = _features(start)
    shifts, smiles = {}, {}
    for t in _POSE_PHASES:
        center, _, mouth = _features(samples[round(t * last)])
        shifts[t] = (center - origin) / span
        smiles[t] = mouth / max(0.01, width) - 1
    # Side views change projected mouth width. For a glance measure the
    # smile on return, and count only the lateral movement that has reversed.
    if preset == "glance":
        horizontal = max(0.0, abs(shifts[0.39][0]) - abs(shifts[0.735][0]))
        smile = smiles[0.735]
    else:
        horizontal = max(abs(x) for x, _ in shifts.values())
        smile = max(smiles[t] for t in (0.39, 0.49, 0.61))
    ordered = sorted(samples.items())
    indices = np.asarray([index for index, _ in ordered], dtype=np.float32)
    centers = np.asarray([_features(points)[0] for _, points in ordered], dtype=np.float32)
    centers = (centers - _features(start)[0]) / span
    eye_changes = np.asarray([np.max(eye_ratios(points) / base) for _, points in ordered])
    mouth_changes = np.asarray(
        [_features(points)[2] / max(0.01, width) - 1 for _, points in ordered]
    )
    # A pose should occupy several samples. A single blink peak or one displaced
    # frame cannot make an otherwise frozen clip pass.
    active = (
        (np.linalg.norm(centers, axis=1) > 0.025)
        | (np.abs(mouth_changes) > 0.05)
        | (eye_changes < 0.72)
    )
    active_run = max(
        (len(run) for run in "".join("1" if value else "0" for value in active).split("0")),
        default=0,
    )
    frame_gaps = np.diff(indices)
    velocities = np.diff(centers, axis=0) / frame_gaps[:, None]
    max_speed = float(np.max(np.linalg.norm(velocities, axis=1))) if len(velocities) else 0
    max_acceleration = 0.0
    if len(velocities) > 1:
        elapsed = (frame_gaps[1:] + frame_gaps[:-1]) / 2
        acceleration = np.linalg.norm(np.diff(velocities, axis=0), axis=1) / elapsed
        max_acceleration = float(np.max(acceleration))
    closed_sample_count = sum(
        np.max(eye_ratios(points) / base) <= 0.62
        for index, points in ordered
        if any(abs(index - round(t * last)) <= 2 for t in blink_times(preset, duration))
    )
    return {
        "closed": round(closed, 3),
        "reopened": round(reopened, 3),
        "horizontal": round(float(horizontal), 3),
        "vertical": round(float(np.ptp([y for _, y in shifts.values()])), 3),
        "smile": round(smile, 3),
        "active_samples": int(active.sum()),
        "active_run": int(active_run),
        "max_face_speed": round(max_speed, 4),
        "max_face_acceleration": round(max_acceleration, 4),
        "closed_samples": int(closed_sample_count),
    }


def sufficient_motion(metrics, preset):
    if not np.isfinite(list(metrics.values())).all():
        return False
    if metrics["closed"] > 0.62 or metrics["reopened"] < 0.72:
        return False
    if "active_samples" in metrics and metrics["active_samples"] < (3 if preset == "blink" else 4):
        return False
    if "active_run" in metrics and metrics["active_run"] < 2:
        return False
    if metrics.get("max_face_speed", 0) > 0.07 or metrics.get("max_face_acceleration", 0) > 0.09:
        return False
    if "closed_samples" in metrics and metrics["closed_samples"] < 2:
        return False
    if preset == "revive":
        return metrics["vertical"] >= 0.055 and metrics["smile"] >= 0.018
    if preset == "glance":
        return metrics["horizontal"] >= 0.065 and metrics["smile"] >= 0.018
    if preset == "turn":
        return metrics["horizontal"] >= 0.065
    return preset == "blink" or (preset == "smile" and metrics["smile"] >= 0.018)


def inspect_video(path, preset, duration, detector, source_points):
    wanted = sample_indices(preset, duration)
    frames = {}
    capture = cv2.VideoCapture(str(path))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not np.isfinite(fps) or abs(fps - 25) > 0.1:
            return None
        count = 0
        while capture.grab():
            if count in wanted:
                ok, bgr = capture.retrieve()
                if not ok:
                    return None
                points = detector.run(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), source_points)
                if (
                    points is None
                    or points.shape != source_points.shape
                    or not np.isfinite(points).all()
                ):
                    return None
                frames[count] = points
            count += 1
            if count > duration * 25:
                return None
        if count != duration * 25 or frames.keys() != wanted:
            return None
        return measure_motion(frames, preset, duration)
    finally:
        capture.release()
