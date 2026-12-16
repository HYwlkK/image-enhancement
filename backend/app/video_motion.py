"""Single-portrait motion schedules and relative LivePortrait expression controls."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Motion:
    blink: float = 0
    smile: float = 0
    gaze: float = 0
    yaw: float = 0
    pitch: float = 0
    roll: float = 0


MOTION_INTENSITIES = {
    "gentle": (0.76, 0.82),
    "natural": (1.0, 1.0),
    "vivid": (1.18, 1.15),
}


def apply_motion_intensity(motion, intensity, safety=1.0, retry=None):
    """Scale head and expression movement while preserving the blink itself."""
    pose, expression = MOTION_INTENSITIES[intensity]
    pose *= safety
    expression *= 0.65 + 0.35 * safety
    if retry == "weak":
        pose = min(1.35, pose * 1.2)
        expression = min(1.25, expression * 1.12)
    elif retry == "unstable":
        pose *= 0.76
        expression *= 0.88
    return Motion(
        blink=motion.blink,
        smile=min(1.2, motion.smile * expression),
        gaze=motion.gaze * pose,
        yaw=motion.yaw * pose,
        pitch=motion.pitch * pose,
        roll=motion.roll * pose,
    )


def _ease(t, start, end):
    x = max(0.0, min(1.0, (t - start) / (end - start)))
    return x * x * (3 - 2 * x)


def _pulse(t, start, peak, release, end):
    return _ease(t, start, peak) * (1 - _ease(t, release, end))


def blink_times(preset, duration):
    if preset == "smile":
        return (0.24,)
    if preset == "glance":
        return (0.13, 0.59) if duration >= 4 else (0.59,)
    if preset == "revive":
        return (0.16, 0.565) if duration >= 4 else (0.17,)
    return (0.22, 0.73) if duration >= 4 else (0.36,)


def motion_at(preset, phase, duration, source_yaw=0.0):
    """The pose loops in normalized time. Eyelid timing stays in seconds."""
    t = phase
    blink = max(
        _pulse((t - center) * duration, -0.145, -0.035, 0.04, 0.235)
        for center in blink_times(preset, duration)
    )
    # Turn toward the camera first if the input is already off-axis.
    side = -1 if source_yaw > 0 else 1
    lift = _pulse(t, 0, 0.31, 0.33, 0.78)
    settle = _pulse(t, 0.38, 0.69, 0.71, 1)
    if preset == "revive":
        nod = _pulse(t, 0.45, 0.605, 0.61, 0.91)
        smile = 0.72 * _pulse(t, 0.135, 0.41, 0.69, 1) + 0.28 * _pulse(t, 0.24, 0.49, 0.51, 0.84)
        return Motion(
            blink,
            smile,
            -side * 1.7 * lift,
            side * (3.0 * lift - 1.3 * settle),
            8.2 * nod - 1.7 * lift + 1.1 * settle,
            side * (1.6 * settle - 1.2 * lift),
        )
    if preset == "glance":
        # Start looking back before the head follows. Smile on the return.
        look = _pulse(t, 0.105, 0.215, 0.42, 0.59)
        turn = _pulse(t, 0.165, 0.39, 0.43, 0.72)
        smile = 0.19 * lift + 0.93 * _pulse(t, 0.48, 0.72, 0.77, 1)
        return Motion(
            blink,
            smile,
            side * (-6.6 * look + 2.6 * _pulse(t, 0.47, 0.555, 0.56, 0.705)),
            side * 15.5 * turn,
            2.9 * _pulse(t, 0.42, 0.585, 0.59, 0.77) - 1.4 * settle,
            side * (2.0 * turn - 1.8 * settle),
        )
    if preset == "turn":
        turn = _pulse(t, 0, 0.245, 0.27, 0.52) - 0.75 * _pulse(t, 0.48, 0.725, 0.745, 1)
        return Motion(
            blink,
            gaze=-side * 2.8 * turn,
            yaw=side * 8.2 * turn,
            pitch=1.3 * settle,
            roll=side * turn,
        )
    if preset == "smile":
        return Motion(
            blink,
            0.78 * _pulse(t, 0.04, 0.47, 0.58, 1),
            yaw=side * 1.3 * lift,
            pitch=1.8 * settle - lift,
            roll=-side * 0.85 * lift,
        )
    if preset == "blink":
        return Motion(
            blink,
            gaze=side * (1.2 * lift - settle),
            yaw=side * (1.6 * lift - settle),
            pitch=1.75 * settle - 0.75 * lift,
            roll=side * 0.6 * lift,
        )
    raise ValueError("Unknown motion preset")


# Lift the corners and cheeks together, narrowing the eyes slightly without
# forcing open a closed mouth. Coordinates follow LivePortrait's editor.
_SMILE = (
    (3, 1, -0.002),
    (7, 1, -0.004),
    (13, 1, -0.002),
    (16, 1, -0.002),
    (14, 0, -0.003),
    (14, 1, -0.015),
    (20, 0, 0.003),
    (20, 1, -0.012),
    (17, 1, 0.001),
    (17, 2, -0.0015),
    (19, 1, -0.010),
    (19, 2, -0.002),
    (11, 1, 0.002),
    (15, 1, 0.002),
)


def expression_offsets(motion):
    import numpy as np

    offsets = np.zeros((1, 21, 3), dtype=np.float32)
    for point, axis, weight in _SMILE:
        offsets[0, point, axis] = weight * motion.smile
    gaze = motion.gaze * (1 - motion.blink)
    offsets[0, 11, 0] = gaze * (0.0007 if gaze > 0 else 0.001)
    offsets[0, 15, 0] = gaze * (0.001 if gaze > 0 else 0.0007)
    return offsets
