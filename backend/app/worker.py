import asyncio
import json
import multiprocessing
import os
import subprocess
import time

from PIL import Image

from .ai_runtime import ai_python, checked_assets
from .processing import child_entry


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
                self.store.cleanup()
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
        started = time.monotonic()
        try:
            options = json.loads(task["options"])
            engine = "restoration" if task["mode"] == "restore" else "sdxl_anime"
            self.ai_process = task["mode"] != "enhance"
            if self.ai_process:
                checked_assets(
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
            timeout = self.settings.ai_run_timeout if self.ai_process else self.settings.run_timeout
            while self.alive():
                if time.monotonic() - started > timeout:
                    self.stop_process()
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
                self.store.finish(
                    identifier, "PROCESSING_FAILED", "图片处理失败，请更换图片或参数后重试。"
                )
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
                self.stop_process()
                if not self.ai_process:
                    self.process.close()
                self.process = None
            if self.settings.auto_cleanup:
                output.with_suffix(".partial").unlink(missing_ok=True)
                current = self.store.query("SELECT status FROM tasks WHERE id=?", (identifier,))
                if current and current[0]["status"] != "succeeded":
                    output.unlink(missing_ok=True)
