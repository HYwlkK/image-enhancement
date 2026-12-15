from itertools import groupby

import cv2
import numpy as np
import pytest

from app.video_detail import PortraitDetail
from app.video_motion import Motion, expression_offsets, motion_at


def samples(preset, duration, source_yaw=0):
    phases = np.linspace(0, 1, duration * 25)
    return [motion_at(preset, phase, duration, source_yaw) for phase in phases]


@pytest.mark.parametrize("preset", ["revive", "glance", "blink", "smile", "turn"])
@pytest.mark.parametrize("duration", [3, 4, 5])
def test_loop_returns_to_neutral_and_has_visible_blinks(preset, duration):
    frames = samples(preset, duration)
    assert frames[0] == frames[-1] == Motion()
    assert all(0 <= frame.blink <= 1 for frame in frames)
    # At 25 fps even a short clip needs multiple frames near full closure.
    groups = groupby(frames, key=lambda frame: frame.blink >= 0.5)
    blinks = [list(group) for closed, group in groups if closed]
    assert blinks
    for blink in blinks:
        assert 4 <= len(blink) <= 9
        assert sum(frame.blink >= 0.9 for frame in blink) >= 2


@pytest.mark.parametrize("duration", [3, 4, 5])
def test_revive_smiles_then_nods_and_lifts_head(duration):
    frames = samples("revive", duration)
    smiles = [frame.smile for frame in frames]
    pitches = [frame.pitch for frame in frames]
    assert max(smiles) > 0.5
    assert max(pitches) > 4
    assert np.argmax(smiles) < np.argmax(pitches)
    assert smiles[np.argmax(pitches)] > 0.4


@pytest.mark.parametrize("source_yaw", [-10, 10])
@pytest.mark.parametrize("duration", [3, 4, 5])
def test_glance_eyes_lead_turn_toward_camera_then_smile(duration, source_yaw):
    frames = samples("glance", duration, source_yaw)
    # Use eyelid-adjusted gaze so looking sideways with closed eyes cannot pass.
    gaze = [abs(expression_offsets(frame)[0, 11, 0]) for frame in frames]
    turn = np.argmax([abs(frame.yaw) for frame in frames])
    smile = np.argmax([frame.smile for frame in frames])
    assert max(gaze) > 0.001
    assert np.argmax(gaze) < turn < smile
    assert frames[turn].yaw * source_yaw < 0
    assert abs(frames[turn].yaw) > 7
    assert abs(frames[smile].yaw) < abs(frames[turn].yaw) / 2
    assert frames[smile].smile > 0.5


def test_legacy_presets_still_move_between_blinks():
    assert any(abs(f.pitch) > 0.5 for f in samples("blink", 4) if f.blink == 0)
    assert max(f.smile for f in samples("smile", 4)) > 0.5
    turns = [f.yaw for f in samples("turn", 4)]
    assert min(turns) < -3 and max(turns) > 3


def test_detail_restores_original_pixels_without_drift_and_protects_background():
    original = np.random.default_rng(42).integers(0, 256, (120, 164, 3), dtype=np.uint8)
    source = original.copy()
    transform = cv2.getRotationMatrix2D((48, 48), 12, 1.2)
    transform[:, 2] += (30, 12)
    crop = {"M_c2o": transform, "M_o2c": cv2.invertAffineTransform(transform)}
    # A blurred reconstruction must retain the sharp original in neutral frames.
    neutral = cv2.warpAffine(source, crop["M_o2c"], (96, 96))
    neutral = cv2.GaussianBlur(neutral, (7, 7), 1.5)
    mask = np.zeros_like(neutral)
    cv2.circle(mask, (48, 48), 38, (255, 255, 255), -1)
    detail = PortraitDetail(source, crop, mask, neutral)
    np.testing.assert_array_equal(detail.compose(neutral), original)
    changed = neutral.copy()
    changed[38:52, 20:74] = 20
    moving = detail.compose(changed)
    matte = cv2.warpAffine(mask[:, :, 0], transform, original.shape[1::-1])
    np.testing.assert_array_equal(moving[matte == 0], original[matte == 0])
    assert np.any(moving[matte == 255] != original[matte == 255])
    np.testing.assert_array_equal(detail.compose(neutral), original)
    np.testing.assert_array_equal(source, original)
