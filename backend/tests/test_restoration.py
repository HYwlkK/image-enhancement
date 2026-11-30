import cv2
import numpy as np
import pytest

from app.restoration import prepare_photo, restore_contrast, tiled_upscale


@pytest.mark.parametrize("width,height", [(131, 97), (1, 5), (256, 128)])
def test_tiled_upscale_preserves_rgb_and_odd_size_boundaries(width, height):
    torch = pytest.importorskip("torch", reason="清晰化张量测试使用独立 AI 环境")
    rgb = np.random.default_rng(7).integers(0, 256, (height, width, 3), dtype=np.uint8)

    class RepeatPixels(torch.nn.Module):
        def forward(self, image):
            return image.repeat_interleave(2, -1).repeat_interleave(2, -2)

    result = tiled_upscale(rgb, RepeatPixels(), torch.device("cpu"), tile=64, overlap=32)
    np.testing.assert_array_equal(result, rgb.repeat(2, axis=0).repeat(2, axis=1))


def test_soft_edge_gains_definition_without_light_or_dark_halos():
    edge = np.full((70, 151), 64, np.uint8)
    edge[:, 76:] = 172
    blurred = cv2.GaussianBlur(edge, (0, 0), 2.4)
    result = prepare_photo(cv2.cvtColor(blurred, cv2.COLOR_GRAY2RGB), blurred)
    restored = cv2.cvtColor(result, cv2.COLOR_RGB2GRAY)
    assert restored.min() >= 63 and restored.max() <= 173
    assert np.diff(restored[32].astype(float)).max() > np.diff(blurred[32].astype(float)).max()


def test_tone_adjustment_uses_input_range_and_preserves_neutral_colors():
    gray = np.tile(np.arange(40, 186, dtype=np.uint8), (32, 1))
    rgb = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    restored = restore_contrast(rgb, gray)
    assert restored.min() < 40 and restored.max() > 185
    np.testing.assert_array_equal(restored[:, :, 0], restored[:, :, 2])
    for values in [np.full_like(gray, 70), np.tile(np.arange(256, dtype=np.uint8), (32, 1))]:
        rgb = cv2.cvtColor(values, cv2.COLOR_GRAY2RGB)
        np.testing.assert_array_equal(restore_contrast(rgb, values), rgb)
