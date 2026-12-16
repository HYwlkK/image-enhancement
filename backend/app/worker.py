import asyncio
import json
import logging
import multiprocessing
import os
import subprocess
import time
from pathlib import Path

from PIL import Image

from .ai_runtime import ai_python, checked_assets
from .processing import child_entry
from .video_runtime import checked_video_assets, video_python

logger = logging.getLogger("manxiang")

VIDEO_ERRORS = {
    "FACE_NOT_FOUND": "没有检测到清晰人脸，请换一张正面人像照片。",
    "FACE_TOO_SMALL": "照片中的人脸太小，请裁剪后重新上传。",
    "MULTIPLE_FACES": "当前动态功能适合单人人像，请裁剪保留一位人物。",
    "VIDEO_OUT_OF_MEMORY": "视频生成可用显存不足，请关闭占用显卡的程序后重试。",
    "VIDEO_GPU_UNAVAILABLE": "动态视频需要可用的 NVIDIA 显卡，请检查显卡驱动。",
    "VIDEO_ENCODING_FAILED": "视频编码失败或无法完整播放，请重新生成。",
    "VIDEO_MOTION_WEAK": "未检测到明显的面部动作，请换一张双眼清晰、无遮挡的正面照片，或选择其他动作重试。",
    "VIDEO_UNSTABLE": "生成的动作存在明显跳变，自动调整后仍未通过检查，请换用更清晰的正面照。",
    "VIDEO_INVALID_OUTPUT": "生成的视频无法完整播放，请重新提交。",
}
VIDEO_STAGES = {"preparing", "detecting", "generating", "encoding", "validating"}


class StaticVideoError(ValueError):
    """Every decoded frame matches the first one."""


class Worker:
    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self.stopped = False
        self.process = None
        self.ai_process = False

    def alive(self):
        return self.process.poll() is None if self.ai_process else self.process.is_alive()

    def stop_process(self):
        if self.alive():
            if self.ai_process and os.name == "nt":
                # Windows venv launchers create another Python process. Stop the
                # task's entire process tree so timeout also releases GPU memory.
                subprocess.run(
                    ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    timeout=10,
                )
            else:
                self.process.terminate()
        if self.ai_process:
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        else:
            self.process.join()

    async def run(self):
        last_cleanup = time.monotonic()
        while not self.stopped:
            for task in self.store.query(
                "SELECT id FROM tasks WHERE status='queued' AND created<?",
                (time.time() - self.settings.queue_timeout,),
            ):
                self.store.finish(task["id"], "QUEUE_TIMEOUT", "排队超过时间限制，请稍后重试。")
            if (
                self.settings.auto_cleanup
                and time.monotonic() - last_cleanup >= self.settings.cleanup_interval
            ):
                try:
                    await asyncio.to_thread(self.store.cleanup)
                except OSError as error:
                    logger.warning("Cleanup deferred type=%s", type(error).__name__)
                last_cleanup = time.monotonic()
            tasks = self.store.query(
                "SELECT * FROM tasks WHERE status='queued' ORDER BY created LIMIT 1"
            )
            if not tasks:
                await asyncio.sleep(0.05)
                continue
            await self.perform(dict(tasks[0]))

    async def perform(self, task):
        identifier = task["id"]
        self.store.execute(
            "UPDATE tasks SET status='running',started=? WHERE id=?", (time.time(), identifier)
        )
        output = self.store.result_path(identifier)
        is_video = task["mode"] == "video"
        started = time.monotonic()
        try:
            options = json.loads(task["options"])
            parameters = json.loads(task["parameters"] or "{}")
            engine = "restoration" if task["mode"] == "restore" else "sdxl_anime"
            self.ai_process = task["mode"] != "enhance"
            if is_video:
                await asyncio.to_thread(checked_video_assets, self.settings.models_dir)
                self.process = subprocess.Popen(
                    [
                        str(video_python()),
                        "-m",
                        "app.video_runner",
                        "--source",
                        str(self.store.image_path(task["image_id"])),
                        "--target",
                        str(output),
                        "--poster",
                        str(self.store.poster_path(identifier)),
                        "--models",
                        str(self.settings.models_dir),
                        "--preset",
                        task["motion_preset"],
                        "--duration",
                        str(int(task["duration_seconds"])),
                        "--status-file",
                        str(self.store.video_status_path(identifier)),
                        "--intensity",
                        parameters.get("motion_intensity", "natural"),
                    ],
                    cwd=str(Path(__file__).resolve().parent.parent),
                    env={
                        **os.environ,
                        "PYTHONDONTWRITEBYTECODE": "1",
                        "HF_HUB_OFFLINE": "1",
                        "TRANSFORMERS_OFFLINE": "1",
                        "CUDA_CACHE_DISABLE": "1",
                    },
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            elif self.ai_process:
                await asyncio.to_thread(
                    checked_assets,
                    "restoration" if engine == "restoration" else "advanced",
                    self.settings.models_dir,
                )
                self.process = subprocess.Popen(
                    [
                        str(ai_python()),
                        "-m",
                        "app.ai_runner",
                        "--source",
                        str(self.store.image_path(task["image_id"])),
                        "--target",
                        str(output),
                        "--engine",
                        engine,
                        "--models",
                        str(self.settings.models_dir),
                        "--options",
                        json.dumps(options),
                        "--mode",
                        task["mode"],
                        "--anime-strength",
                        parameters.get("anime_strength", "natural"),
                        "--restoration-strength",
                        parameters.get("restoration_strength", "standard"),
                    ],
                    cwd=str(ai_python().parents[1].parent / "backend"),
                    env={
                        **os.environ,
                        "PYTHONDONTWRITEBYTECODE": "1",
                        "HF_HUB_OFFLINE": "1",
                        "TRANSFORMERS_OFFLINE": "1",
                        "CUDA_CACHE_DISABLE": "1",
                    },
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            else:
                self.process = multiprocessing.get_context("spawn").Process(
                    target=child_entry,
                    args=(
                        str(self.store.image_path(task["image_id"])),
                        str(output),
                        options,
                    ),
                    daemon=True,
                )
                self.process.start()
            timeout = (
                self.settings.video_run_timeout
                if is_video
                else (
                    self.settings.ai_run_timeout if self.ai_process else self.settings.run_timeout
                )
            )
            while self.alive():
                if is_video:
                    self.update_video_progress(identifier)
                if time.monotonic() - started > timeout:
                    await asyncio.to_thread(self.stop_process)
                    self.store.finish(
                        identifier, "PROCESSING_TIMEOUT", "处理超过时间限制，请缩小图片后重试。"
                    )
                    return
                await asyncio.sleep(0.05)
            exitcode = (
                self.process.wait()
                if self.ai_process
                else (self.process.join() or self.process.exitcode)
            )
            if exitcode != 0 or not output.is_file():
                code, message = "PROCESSING_FAILED", "图片处理失败，请更换图片或参数后重试。"
                if is_video:
                    code, message = self.video_failure(identifier)
                self.store.finish(identifier, code, message)
            elif is_video:
                self.store.execute(
                    "UPDATE tasks SET stage='validating',progress=99 WHERE id=?", (identifier,)
                )
                try:
                    size, metadata = await asyncio.to_thread(self.validate_video, task)
                except StaticVideoError:
                    self.store.finish(
                        identifier, "VIDEO_MOTION_WEAK", VIDEO_ERRORS["VIDEO_MOTION_WEAK"]
                    )
                except (OSError, ValueError):
                    self.store.finish(
                        identifier, "VIDEO_INVALID_OUTPUT", VIDEO_ERRORS["VIDEO_INVALID_OUTPUT"]
                    )
                else:
                    self.store.finish(identifier, result_size=size, video_metadata=metadata)
            else:
                with Image.open(output) as result:
                    self.store.finish(identifier, result_size=result.size)
        except asyncio.CancelledError:
            self.store.finish(identifier, "SERVICE_RESTARTED", "服务已停止，请重新提交处理。")
            raise
        except Exception:
            self.store.finish(identifier, "PROCESSING_FAILED", "处理服务出现异常，请稍后重试。")
        finally:
            if self.process is not None:
                await asyncio.to_thread(self.stop_process)
                if not self.ai_process:
                    self.process.close()
                self.process = None
            if self.settings.auto_cleanup:
                try:
                    output.with_suffix(".partial").unlink(missing_ok=True)
                    current = self.store.query("SELECT status FROM tasks WHERE id=?", (identifier,))
                    if current and current[0]["status"] != "succeeded":
                        self.store.remove_outputs(task)
                    elif is_video:
                        self.store.video_status_path(identifier).unlink(missing_ok=True)
                except OSError as error:
                    logger.warning("Output cleanup deferred type=%s", type(error).__name__)

    def video_status(self, identifier):
        path = self.store.video_status_path(identifier)
        try:
            if path.stat().st_size > 16 * 1024:
                return {}
            status = json.loads(path.read_text("utf-8"))
            return status if isinstance(status, dict) else {}
        except (OSError, ValueError):
            return {}

    def update_video_progress(self, identifier):
        status = self.video_status(identifier)
        stage, progress = status.get("stage"), status.get("progress")
        if stage in VIDEO_STAGES and type(progress) is int and 0 <= progress <= 99:
            self.store.execute(
                "UPDATE tasks SET stage=?,progress=max(coalesce(progress,0),?) WHERE id=? AND status='running'",
                (stage, progress, identifier),
            )

    def video_failure(self, identifier):
        code = self.video_status(identifier).get("error_code")
        if code in VIDEO_ERRORS:
            return code, VIDEO_ERRORS[code]
        return "VIDEO_PROCESSING_FAILED", "视频生成失败，请更换单人人像照片或动作后重试。"

    def validate_video(self, task):
        import math

        import cv2

        output = self.store.result_path(task["id"])
        capture = cv2.VideoCapture(str(output))
        try:
            if not capture.isOpened():
                raise ValueError("Video cannot be decoded")
            fps = capture.get(cv2.CAP_PROP_FPS)
            if not math.isfinite(fps) or abs(fps - 25) > 0.1:
                raise ValueError("Unexpected video frame rate")
            frame_count, size = 0, None
            first_frame, changed = None, False
            while True:
                valid, frame = capture.read()
                if not valid:
                    break
                if frame is None or not frame.size:
                    raise ValueError("Empty video frame")
                current_size = (frame.shape[1], frame.shape[0])
                if size is None:
                    size = current_size
                if current_size != size or min(size) <= 0 or max(size) > 1280:
                    raise ValueError("Unexpected video dimensions")
                # A loop may end at its starting pose. Check all frames until one differs.
                if first_frame is None:
                    first_frame = frame
                elif not changed:
                    changed = cv2.norm(first_frame, frame, cv2.NORM_INF) > 0
                frame_count += 1
                if frame_count > 126:
                    raise ValueError("Unexpected video length")
            duration = frame_count / fps
            if size is None or abs(duration - task["duration_seconds"]) > 0.1:
                raise ValueError("Unexpected video duration")
            with Image.open(self.store.poster_path(task["id"])) as poster:
                if poster.format != "PNG" or poster.size != size:
                    raise ValueError("Invalid video poster")
                poster.verify()
            if not changed:
                raise StaticVideoError("No change between decoded frames")
            return size, {"fps": fps, "duration_seconds": round(duration, 3)}
        finally:
            capture.release()
