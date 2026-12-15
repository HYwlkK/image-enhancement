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


def samples(preset, duration, eyes=(0.05, 0.08)):
    frames = dict.fromkeys(sample_indices(preset, duration), face())
    for phase in blink_times(preset, duration):
        frames[round(phase * (duration * 25 - 1))] = face(eyes)
    return frames


@pytest.mark.parametrize("duration", [3, 4, 5])
def test_blink_must_close_both_eyes_together_and_reopen(duration):
    frames = samples("blink", duration)
    assert sufficient_motion(measure_motion(frames, "blink", duration), "blink")
    frames[round(0.90 * (duration * 25 - 1))] = face((0.05, 1))
    assert not sufficient_motion(measure_motion(frames, "blink", duration), "blink")
    for eyes in [(1, 1), (0.80, 0.75), (1, 0.05), (0.05, 1)]:
        frames = samples("blink", duration, eyes)
        assert not sufficient_motion(measure_motion(frames, "blink", duration), "blink")


def test_winks_at_different_times_are_not_a_blink():
    frames = samples("blink", 5, (0.1, 1))
    frames[round(0.73 * 124)] = face((1, 0.1))
    assert not sufficient_motion(measure_motion(frames, "blink", 5), "blink")


@pytest.mark.parametrize("duration", [3, 4, 5])
def test_glance_needs_turn_then_smile_on_return(duration):
    last = duration * 25 - 1
    frames = samples("glance", duration)
    turn, returned = round(0.39 * last), round(0.735 * last)
    frames[turn] = face(x=-25, smile=0.10)
    assert not sufficient_motion(measure_motion(frames, "glance", duration), "glance")
    frames[returned] = face(x=-24, smile=0.08)
    assert not sufficient_motion(measure_motion(frames, "glance", duration), "glance")
    frames[returned] = face(smile=0.08)
    metrics = measure_motion(frames, "glance", duration)
    assert metrics["horizontal"] == 0.25 and metrics["smile"] == 0.08
    assert sufficient_motion(metrics, "glance")
    frames[turn] = face()
    assert not sufficient_motion(measure_motion(frames, "glance", duration), "glance")


def test_revive_needs_both_smile_and_nod():
    frames = samples("revive", 5)
    frames[round(0.49 * 124)] = face(smile=0.1)
    assert not sufficient_motion(measure_motion(frames, "revive", 5), "revive")
    frames[round(0.61 * 124)] = face(y=18)
    assert sufficient_motion(measure_motion(frames, "revive", 5), "revive")
    frames[round(0.49 * 124)] = face(smile=0.005)
    assert not sufficient_motion(measure_motion(frames, "revive", 5), "revive")


def test_smile_excludes_mouth_changes_during_blink():
    frames = samples("smile", 5)
    frames[round(0.24 * 124)] = face((0.1, 0.1), smile=0.07)
    assert not sufficient_motion(measure_motion(frames, "smile", 5), "smile")
    frames[round(0.49 * 124)] = face(smile=0.07)
    assert sufficient_motion(measure_motion(frames, "smile", 5), "smile")


@pytest.mark.parametrize("fps,count", [(24, 75), (25, 74), (25, 76), (25, 75)])
def test_inspection_checks_decoded_duration_fps_and_landmarks(tmp_path, fps, count):
    video = tmp_path / "test.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), fps, (80, 64))
    assert writer.isOpened()
    try:
        for _ in range(count):
            writer.write(np.zeros((64, 80, 3), dtype=np.uint8))
    finally:
        writer.release()
    detector = Mock()
    detector.run.return_value = face()
    metrics = inspect_video(video, "blink", 3, detector, face())
    if (fps, count) != (25, 75):
        assert metrics is None
        return
    assert detector.run.call_count == len(sample_indices("blink", 3))
    assert not sufficient_motion(metrics, "blink")
    for invalid in [None, np.zeros((5, 2)), face() * np.nan]:
        detector.run.return_value = invalid
        assert inspect_video(video, "blink", 3, detector, face()) is None
