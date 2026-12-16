"""Offline portrait animation in an isolated, terminable video worker."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .video_motion import (
    MOTION_INTENSITIES,
    Motion,
    apply_motion_intensity,
    expression_offsets,
    motion_at,
)
from .video_runtime import VIDEO_PRESETS, checked_video_assets

os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


class VideoError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def write_status(path, stage, progress, **extra):
    if path is None:
        return
    temporary = path.with_suffix(".status-partial")
    temporary.write_text(
        json.dumps({"stage": stage, "progress": progress, **extra}, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary.replace(path)


def prepare_portrait(image, models):
    import cv2
    import numpy as np
    from src.utils.crop import crop_image
    from src.utils.human_landmark_runner import LandmarkRunner

    from .neural import detect_faces

    faces = detect_faces(image, models, threshold=0.80, limit=16)
    if not faces:
        raise VideoError("FACE_NOT_FOUND", "没有检测到清晰人脸，请使用正面、无遮挡的人像照片。")
    faces = sorted(faces, key=lambda face: float(face[2] * face[3]), reverse=True)
    face = faces[0]
    if min(face[2:4]) < 64:
        raise VideoError("FACE_TOO_SMALL", "照片中的人脸太小，请裁剪出人物上半身或换一张清晰照片。")
    if len(faces) > 1 and faces[1][2] * faces[1][3] > face[2] * face[3] * 0.22:
        raise VideoError("MULTIPLE_FACES", "当前动作模板面向单人人像，请先裁剪保留一位人物。")
    # YuNet supplies five landmarks; the dedicated model refines them to 203 points.
    points = np.asarray(face[4:14], dtype=np.float32).reshape(5, 2)
    points[:2] = points[:2][np.argsort(points[:2, 0])]
    points[3:] = points[3:][np.argsort(points[3:, 0])]
    landmark = LandmarkRunner(
        ckpt_path=str(models / "video/liveportrait/landmark.onnx"), onnx_provider="cpu"
    )
    refined = landmark.run(image, points)
    if not np.isfinite(refined).all():
        raise VideoError("FACE_NOT_FOUND", "无法稳定定位五官，请换一张正面、无遮挡的照片。")
    crop = crop_image(image, refined, dsize=512, scale=2.3, vy_ratio=-0.125)
    crop["landmarks"] = refined
    crop["detector"] = landmark
    crop["input"] = cv2.resize(crop["img_crop"], (256, 256), interpolation=cv2.INTER_AREA)
    return crop


def generate(args):
    import cv2
    import imageio_ffmpeg
    import numpy as np
    import torch
    from PIL import Image

    from .video_detail import PortraitDetail
    from .video_quality import eye_ratios, inspect_video, sufficient_motion

    write_status(args.status_file, "preparing", 0)
    models = checked_video_assets(args.models)
    if not torch.cuda.is_available():
        raise VideoError(
            "VIDEO_GPU_UNAVAILABLE", "动态视频需要可用的 NVIDIA 显卡，请检查显卡驱动。"
        )
    torch.set_num_threads(4)
    torch.backends.cudnn.benchmark = False
    runtime = models / "video/liveportrait-runtime"
    sys.path.insert(0, str(runtime))
    from src.config.inference_config import InferenceConfig
    from src.live_portrait_wrapper import LivePortraitWrapper
    from src.utils.camera import get_rotation_matrix

    cv2.setNumThreads(3)

    with Image.open(args.source) as original:
        source = original.convert("RGB")
        source.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        # yuv420p requires even dimensions. Pad one edge without distorting the image.
        width = source.width + source.width % 2
        height = source.height + source.height % 2
        image = np.pad(
            np.asarray(source),
            ((0, height - source.height), (0, width - source.width), (0, 0)),
            mode="edge",
        )
    write_status(args.status_file, "detecting", 2)
    crop = prepare_portrait(image, models)
    base = models / "video/liveportrait/base_models"
    cfg = InferenceConfig(
        models_config=str(runtime / "src/config/models.yaml"),
        checkpoint_F=str(base / "appearance_feature_extractor.pth"),
        checkpoint_M=str(base / "motion_extractor.pth"),
        checkpoint_G=str(base / "spade_generator.pth"),
        checkpoint_W=str(base / "warping_module.pth"),
        checkpoint_S=str(
            models / "video/liveportrait/retargeting_models/stitching_retargeting_module.pth"
        ),
        flag_use_half_precision=True,
        flag_do_torch_compile=False,
        mask_crop=np.asarray(
            Image.open(runtime / "src/utils/resources/mask_template.png").convert("RGB")
        ),
    )
    wrapper = LivePortraitWrapper(cfg)
    encoded = wrapper.prepare_source(crop["input"])
    with torch.inference_mode():
        info = wrapper.get_kp_info(encoded)
        feature = wrapper.extract_feature_3d(encoded)
        source_kp = wrapper.transform_keypoint(info)
        source_yaw = float(info["yaw"].item())
        closed = wrapper.calc_combined_eye_ratio([[0.0]], crop["landmarks"])
        aperture = float(closed[0, :2].mean().item())
        neutral = wrapper.calc_combined_eye_ratio([[aperture]], crop["landmarks"])
        eye_delta = wrapper.retarget_eye(source_kp, closed) - wrapper.retarget_eye(
            source_kp, neutral
        )

        def render(motion, strength):
            rotation = get_rotation_matrix(
                info["pitch"] + motion.pitch, info["yaw"] + motion.yaw, info["roll"] + motion.roll
            )
            expression = info["exp"] + source_kp.new_tensor(expression_offsets(motion))
            driven = info["scale"][..., None] * (info["kp"] @ rotation + expression)
            driven[:, :, :2] += info["t"][:, None, :2]
            # Offset the face center with the neck rotation, in model coordinates.
            driven[:, :, 0] -= 0.006 * motion.yaw
            driven[:, :, 1] += 0.006 * motion.pitch
            driven += eye_delta * (strength * motion.blink)
            stitched = wrapper.stitching(source_kp, driven)
            out = wrapper.warp_decode(feature, source_kp, stitched)["out"]
            return wrapper.parse_output(out)[0]

        baseline = render(Motion(), 0)
        detail = PortraitDetail(image, crop, cfg.mask_crop, baseline)
        # Narrow eyes often need a stronger delta. Check the composited face
        # and cap the gain so the retargeter cannot squeeze the whole face.
        strength = min(1.42, max(1.07, 0.35 / max(aperture, 0.1)))
        initial = np.maximum(0.02, eye_ratios(crop["landmarks"]))
        for _ in range(2):
            probe = detail.compose(render(Motion(blink=1), strength))
            observed = crop["detector"].run(probe, crop["landmarks"])
            if np.max(eye_ratios(observed) / initial) < 0.28:
                break
            strength = min(1.65, strength + 0.17)

    # Reduce turning for small or already angled faces. Expression and blink
    # keep their own scaling so low intensity remains visibly animated.
    eye_distance = float(np.linalg.norm(crop["landmarks"][0] - crop["landmarks"][24]))
    sharpness = float(cv2.Laplacian(crop["input"], cv2.CV_32F).var())
    safety = min(1.0, max(0.78, eye_distance / 70), max(0.82, sharpness / 42))
    safety *= 1 - 0.22 * max(0.0, min(1.0, (abs(source_yaw) - 12) / 20))
    intensity = getattr(args, "intensity", "natural")
    partial = args.target.with_suffix(".partial.mp4")
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        "25",
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-threads",
        "2",
        str(partial),
    ]

    def encode_pass(adjustment):
        encoder = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        frame_count = args.duration * 25
        try:
            with torch.inference_mode():
                for index in range(frame_count):
                    phase = index / (frame_count - 1)
                    if index == 0 or index == frame_count - 1:
                        frame = image
                    else:
                        motion = apply_motion_intensity(
                            motion_at(args.preset, phase, args.duration, source_yaw),
                            intensity,
                            safety=safety,
                            retry=adjustment,
                        )
                        frame = detail.compose(render(motion, strength))
                    if index == 0:
                        Image.fromarray(frame).save(args.poster, "PNG")
                    encoder.stdin.write(np.ascontiguousarray(frame).tobytes())
                    if index % 5 == 0 or index == frame_count - 1:
                        write_status(
                            args.status_file, "generating", 5 + int(89 * (index + 1) / frame_count)
                        )
            write_status(args.status_file, "encoding", 95)
            encoder.stdin.close()
            if encoder.wait(timeout=30) != 0:
                raise VideoError("VIDEO_ENCODING_FAILED", "视频编码失败，请重新生成。")
        finally:
            if encoder.poll() is None:
                encoder.kill()
                encoder.wait(timeout=5)

    metrics = None
    adjustment = None
    for attempt in range(2):
        encode_pass(adjustment)
        write_status(args.status_file, "validating", 98, attempt=attempt + 1)
        metrics = inspect_video(
            partial, args.preset, args.duration, crop["detector"], crop["landmarks"]
        )
        if metrics is None:
            raise VideoError("VIDEO_ENCODING_FAILED", "生成的视频无法完整播放，请重试。")
        if sufficient_motion(metrics, args.preset):
            break
        unstable = (
            metrics.get("max_face_speed", 0) > 0.07
            or metrics.get("max_face_acceleration", 0) > 0.09
        )
        adjustment = "unstable" if unstable else "weak"
    else:
        if adjustment == "unstable":
            raise VideoError("VIDEO_UNSTABLE", "人物动作存在明显跳变，请换一张更清晰的正面照片。")
        raise VideoError(
            "VIDEO_MOTION_WEAK", "未检测到持续明显的面部动作，请使用双眼清晰的正面照片。"
        )

    partial.replace(args.target)
    write_status(
        args.status_file,
        "complete",
        100,
        width=width,
        height=height,
        fps=25,
        duration_seconds=args.duration,
        motion=metrics,
        attempts=attempt + 1,
        motion_intensity=intensity,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--poster", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--preset", choices=[item["id"] for item in VIDEO_PRESETS], required=True)
    parser.add_argument("--duration", type=int, choices=[3, 4, 5], default=5)
    parser.add_argument("--status-file", type=Path)
    parser.add_argument("--intensity", choices=list(MOTION_INTENSITIES), default="natural")
    args = parser.parse_args()
    try:
        generate(args)
    except Exception as error:
        if os.getenv("MANXIANG_VIDEO_DEBUG") == "1":
            import traceback

            traceback.print_exc()
        code = getattr(error, "code", "VIDEO_PROCESSING_FAILED")
        message = (
            str(error)
            if isinstance(error, VideoError)
            else "动态视频生成失败，请更换照片或稍后重试。"
        )
        if "out of memory" in str(error).lower():
            code, message = "VIDEO_OUT_OF_MEMORY", "显存不足，请关闭其他使用显卡的程序后重试。"
        write_status(args.status_file, "failed", None, error_code=code, error_message=message)
        print(f"Video engine failed: {type(error).__name__}", flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
