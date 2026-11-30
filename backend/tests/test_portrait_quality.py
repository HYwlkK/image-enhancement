import cv2
import numpy as np
from PIL import Image

from app.dct_portrait import _TEMPLATE, needs_protection, retain_face_details
from app.diffusion import warm_light, working_image
from app.portrait import face_transform


def test_warm_portrait_preserves_small_and_obscured_faces_only():
    # The partly hidden person in a group photo can have a large detection box.
    guide = np.full((480, 640, 3), 65, dtype=np.uint8)
    guide[54:57, 38:43] = 245
    guide[174:177, 213:218] = 245
    base = np.zeros_like(guide)
    faces = [
        np.array([20, 25, 40, 60, *([0] * 10), 0.94]),
        np.array([150, 100, 130, 150, *([0] * 10), 0.76]),
        np.array([380, 80, 210, 230, *([0] * 10), 0.95]),
    ]
    output = retain_face_details(base, guide, faces)
    assert output[55, 40, 0] > 150 and output[175, 215, 0] > 150
    np.testing.assert_array_equal(output[195, 485], base[195, 485])
    np.testing.assert_array_equal(output[0, 0], base[0, 0])


def test_five_point_alignment_preserves_rotation_and_uniform_scale():
    angle = np.radians(18)
    rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    original = _TEMPLATE @ rotation.T * 1.7 + [200, 140]
    face = np.array([200, 140, 600, 650, *original.ravel(), 0.96])
    transform = face_transform(face, _TEMPLATE)
    restored = cv2.transform(original.astype(np.float32)[None], transform)[0]
    np.testing.assert_allclose(restored, _TEMPLATE, atol=1e-3)
    np.testing.assert_allclose(transform[:, :2].T @ transform[:, :2], np.eye(2) / 1.7**2, atol=1e-6)


def test_tiny_and_degenerate_faces_do_not_receive_strong_redrawing():
    tiny = np.array([0, 0, 50, 50, *(_TEMPLATE / 6).ravel(), 0.96])
    assert needs_protection(tiny, (512, 512))
    collapsed = np.array([0, 0, 100, 100, *([25, 25] * 5), 0.99])
    assert face_transform(collapsed, _TEMPLATE) is None


def test_warm_light_preserves_dark_lines_and_lifts_highlights():
    painted = np.full((80, 80, 3), 195, dtype=np.uint8)
    painted[:, 35:40] = 20
    corrected = warm_light(painted, painted, [])
    assert corrected[:30, :30, 0].mean() > painted[:30, :30, 0].mean()
    assert corrected[:, 35:40].mean() < 27


def test_diffusion_padding_retains_long_portrait_instead_of_stretching():
    image = Image.new("RGB", (180, 900), (120, 70, 30))
    padded, (left, top, width, height) = working_image(image)
    assert padded.width % 64 == padded.height % 64 == 0
    # Integer raster dimensions may differ by half a pixel after uniform scaling.
    assert abs(height / width - 5) <= 2.5 / width
    assert padded.width >= width and padded.height >= height
    assert padded.getpixel((left + width // 2, top + height // 2)) == (120, 70, 30)
