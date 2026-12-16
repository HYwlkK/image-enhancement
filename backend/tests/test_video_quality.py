from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from app.video_motion import blink_times
from app.video_quality import inspect_video, measure_motion, sample_indices, sufficient_motion


def face(eyes=(1, 1), smile=0, x=0, y=0):
    points = np.zeros((203, 2), dtype=np.float32)
    for index, aperture in enumerate(eyes):
        start = index * 24
        center = 50 + index * 100
        points[start] = center - 20, 60
        points[start + 12] = center + 20, 60
        points[start + 6] = center, 60 - 6 * aperture
        points[start + 18] = center, 60 + 6 * aperture
    points[48] = 100 - 34 * (1 + smile), 125
    points[66] = 100 + 34 * (1 + smile), 125
    return points + (x, y)


def triangle(phase, left, peak, right):
    return max(0, min((phase - left) / (peak - left), (right - phase) / (right - peak)))


def trajectory(preset, duration, wink=False, smile=True, return_to_camera=True):
    last = duration * 25 - 1
    frames = {}
    for index in sample_indices(preset, duration):
        t = index / last
        aperture = (
            0.08
            if any(abs(index - round(x * last)) <= 2 for x in blink_times(preset, duration))
            else 1
        )
        eyes = (aperture, 1 if wink else aperture)
        x = 3 * np.sin(t * np.pi * 2)
        y = 0
        mouth = 0
        if preset in ("glance", "turn"):
            x += 24 * triangle(t, 0.12, 0.39, 0.72)
            if not return_to_camera and t > 0.39:
                x = 24
        if preset == "revive":
            y = 18 * triangle(t, 0.42, 0.61, 0.92)
        if preset in ("revive", "smile", "glance") and smile:
            mouth = 0.10 * triangle(
                t, 0.38 if preset == "glance" else 0.14, 0.735 if preset == "glance" else 0.49, 1
            )
        frames[index] = face(eyes, smile=mouth, x=x, y=y)
    return frames


@pytest.mark.parametrize("preset", ["revive", "glance", "turn", "blink", "smile"])
@pytest.mark.parametrize("duration", [3, 4, 5])
def test_continuous_sequences_close_both_eyes_and_return(preset, duration):
    metrics = measure_motion(trajectory(preset, duration), preset, duration)
    assert sufficient_motion(metrics, preset), metrics


def test_winks_and_missing_reopening_are_rejected():
    for preset in ("revive", "glance", "blink"):
        frames = trajectory(preset, 5, wink=True)
        assert not sufficient_motion(measure_motion(frames, preset, 5), preset)
        frames = trajectory(preset, 5)
        frames[round(0.9 * 124)] = face((0.08, 0.08))
        assert not sufficient_motion(measure_motion(frames, preset, 5), preset)


@pytest.mark.parametrize("preset", ["revive", "glance", "blink"])
def test_isolated_peak_frames_cannot_make_a_frozen_clip_pass(preset):
    frames = {index: face() for index in sample_indices(preset, 5)}
    frames[round(blink_times(preset, 5)[0] * 124)] = face((0.08, 0.08))
    frames[round(0.39 * 124)] = face(x=24)
    frames[round(0.49 * 124)] = face(smile=0.1)
    frames[round(0.61 * 124)] = face(y=18)
    frames[round(0.735 * 124)] = face(smile=0.1)
    assert not sufficient_motion(measure_motion(frames, preset, 5), preset)


def test_glance_requires_smile_and_a_return_to_camera():
    for smile, returned in [(False, True), (True, False)]:
        frames = trajectory("glance", 5, smile=smile, return_to_camera=returned)
        assert not sufficient_motion(measure_motion(frames, "glance", 5), "glance")


def test_single_frame_head_jump_is_rejected():
    frames = trajectory("revive", 5)
    frames[60] = frames[60] + (95, 0)
    metrics = measure_motion(frames, "revive", 5)
    assert metrics["max_face_speed"] > 0.07
    assert not sufficient_motion(metrics, "revive")


@pytest.mark.parametrize("fps,count", [(24, 75), (25, 74), (25, 76), (25, 75)])
def test_inspection_checks_decoded_duration_fps_and_landmarks(tmp_path, fps, count):
    path = tmp_path / "test.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (80, 64))
    assert writer.isOpened()
    try:
        for _ in range(count):
            writer.write(np.zeros((64, 80, 3), dtype=np.uint8))
    finally:
        writer.release()
    detector = Mock()
    detector.run.return_value = face()
    metrics = inspect_video(path, "blink", 3, detector, face())
    if (fps, count) != (25, 75):
        assert metrics is None
        return
    assert detector.run.call_count == len(sample_indices("blink", 3))
    assert not sufficient_motion(metrics, "blink")
    for invalid in [None, np.zeros((5, 2)), face() * np.nan]:
        detector.run.return_value = invalid
        assert inspect_video(path, "blink", 3, detector, face()) is None
