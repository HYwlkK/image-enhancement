"""Carry original image detail along with the model's facial motion."""

import cv2
import numpy as np


class PortraitDetail:
    """Estimate backward flow against a fixed neutral render to avoid drift."""

    def __init__(self, image, crop, mask, baseline):
        self.image = image
        self.neutral = baseline.astype(np.float32)
        self.gray = cv2.cvtColor(baseline, cv2.COLOR_RGB2GRAY)
        self.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        self.flow.setFinestScale(0)
        self.grid = np.indices(baseline.shape[:2], dtype=np.float32)[::-1].transpose(1, 2, 0)
        # Work only in the visible footprint of the crop. A single resampling of
        # the full-resolution photo preserves hair and skin outside new features.
        self.rotation = crop["M_c2o"][:2, :2].astype(np.float32)
        h, w = image.shape[:2]
        matte = cv2.warpAffine(mask[:, :, 0], crop["M_c2o"][:2], (w, h))
        x, y, cw, ch = cv2.boundingRect(matte)
        self.roi = np.s_[y : y + ch, x : x + cw]
        self.weight = matte[self.roi].astype(np.float32)[:, :, None] / 255
        self.xy = np.indices((ch, cw), dtype=np.float32)[::-1].transpose(1, 2, 0).copy()
        self.xy += (x, y)
        self.uv = cv2.transform(self.xy, crop["M_o2c"][:2])

    def compose(self, render):
        gray = cv2.cvtColor(render, cv2.COLOR_RGB2GRAY)
        delta = self.flow.calc(gray, self.gray, None)
        delta = cv2.GaussianBlur(delta, (0, 0), 1.35)
        aligned = cv2.remap(
            self.neutral, self.grid + delta, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        # Closed eyes and newly visible lip surfaces have no original texture.
        # Prefer generated pixels where the neutral render cannot explain them.
        residual = render.astype(np.float32) - aligned
        error = cv2.GaussianBlur(np.mean(np.abs(residual), axis=2), (0, 0), 3.3)
        confidence = np.clip(error * 0.055 - 0.035, 0, 1)
        correction = (1 - confidence[:, :, None]) * residual
        weight = cv2.remap(confidence, self.uv, None, cv2.INTER_LINEAR)[:, :, None]
        uv_motion = cv2.remap(delta, self.uv, None, cv2.INTER_LINEAR)
        sample = self.xy + cv2.transform(uv_motion, self.rotation) * self.weight
        sharp = cv2.remap(
            self.image, sample, None, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
        ).astype(np.float32)
        model = cv2.remap(render, self.uv, None, cv2.INTER_CUBIC)
        adjust = cv2.remap(correction, self.uv, None, cv2.INTER_LINEAR)
        output = self.image.copy()
        refined = sharp + self.weight * (adjust + weight * (model - sharp))
        output[self.roi] = np.clip(refined + 0.5, 0, 255).astype(np.uint8)
        return output
