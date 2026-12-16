import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .ai_runtime import ai_ready
from .config import InstanceLock, Settings
from .errors import AppError, not_found
from .neural import model_ready
from .processing import decode_upload
from .schemas import TaskInput, VideoTaskInput, load_styles
from .store import Store
from .video_runtime import VIDEO_PRESETS, video_ready
from .worker import Worker

COOKIE = "manxiang_session"
logger = logging.getLogger("manxiang")


class VideoFileResponse(FileResponse):
    """Keep the result available until a range response finishes sending."""

    def __init__(self, store, path, **kwargs):
        super().__init__(path, **kwargs)
        self.store = store

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.store.release_video_file(self.path)


def iso(timestamp):
    return (
        datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
        if timestamp is not None
        else None
    )


def error_response(status, code, message, request_id):
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request_id}}, status_code=status
    )


class RequestBoundary:
    """Enforce limits while receiving, before multipart allocation; check same-origin writes."""

    def __init__(self, app, settings):
        self.app, self.settings = app, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        headers = dict(scope["headers"])
        limit = self.settings.max_file_bytes + 64 * 1024
        if scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            host = headers.get(b"host", b"").decode("latin-1")
            expected = self.settings.public_origin or f"{scope['scheme']}://{host}"
            origin = headers.get(b"origin", b"").decode("latin-1")
            if (origin and origin != expected) or headers.get(b"sec-fetch-site") == b"cross-site":
                await error_response(
                    403, "ORIGIN_REJECTED", "请求来源不受信任，请从工作台提交。", request_id
                )(scope, receive, send)
                return
        if b"content-length" in headers:
            try:
                length = int(headers[b"content-length"])
            except ValueError:
                length = limit + 1
            if length < 0 or length > limit:
                await error_response(
                    413, "IMAGE_TOO_LARGE", "上传内容过大，单张图片不能超过 10 MiB。", request_id
                )(scope, receive, send)
                return
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise AppError(413, "IMAGE_TOO_LARGE", "上传内容过大，单张图片不能超过 10 MiB。")
            return message

        async def secured_send(message):
            if message["type"] == "http.response.start":
                policy = "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
                if scope["path"] in {"/docs", "/redoc"}:
                    policy = "default-src 'self'; img-src 'self' data: https://fastapi.tiangolo.com; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
                message.setdefault("headers", []).extend(
                    [
                        (b"x-request-id", request_id.encode()),
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"cache-control", b"no-store"),
                        (b"content-security-policy", policy.encode()),
                    ]
                )
            await send(message)

        await self.app(scope, limited_receive, secured_send)


def create_app(settings: Settings | None = None, start_worker=True):
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        lock = InstanceLock(settings.data_dir)
        store = None
        background = None
        try:
            store = Store(settings.data_dir, settings.retention, settings.auto_cleanup)
            store.recover()
            store.cleanup()
            app.state.store = store
            try:
                app.state.styles = load_styles(settings.styles_file)
            except (OSError, ValueError, TypeError):
                logger.error("Style configuration unavailable")
                app.state.styles = {}
            worker = Worker(store, settings)
            if app.state.styles and not (
                ai_ready("advanced", settings.models_dir)
                and model_ready("dct_anime", settings.models_dir)
            ):
                for style in app.state.styles.values():
                    style.available = False
                    style.unavailable_reason = (
                        "暖光日漫需要已安装的 AI 引擎和至少 8 GB 显存的 NVIDIA 显卡。"
                    )
            app.state.restoration_ready = ai_ready("restoration", settings.models_dir)
            app.state.video_ready = video_ready(settings.models_dir)
            app.state.worker = worker
            if start_worker:
                background = asyncio.create_task(worker.run())
                app.state.background = background
            yield
        finally:
            if background:
                background.cancel()
                with suppress(asyncio.CancelledError):
                    await background
            if store:
                store.close()
            lock.close()

    app = FastAPI(title="漫像交融 API", version="4.0.0", lifespan=lifespan)
    app.add_middleware(RequestBoundary, settings=settings)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.exception_handler(AppError)
    async def application_error(request, exc):
        return error_response(exc.status, exc.code, exc.message, request.state.request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        fields = ", ".join(".".join(str(p) for p in e["loc"][1:]) or "请求" for e in exc.errors())
        return error_response(
            422,
            "INVALID_OPTIONS",
            f"参数无效（{fields}），请检查模式、风格及数值范围。",
            request.state.request_id,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error_response(
            exc.status_code,
            "RESOURCE_NOT_FOUND" if exc.status_code == 404 else "INVALID_REQUEST",
            "资源不存在。" if exc.status_code == 404 else "请求格式无效，请重试。",
            request.state.request_id,
        )

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        logger.error(
            "Internal error request_id=%s type=%s", request.state.request_id, type(exc).__name__
        )
        return error_response(
            500, "INTERNAL_ERROR", "服务出现异常，请稍后重试。", request.state.request_id
        )

    def owner(request: Request):
        key = request.app.state.store.session(request.cookies.get(COOKIE))
        if key is None:
            raise not_found()
        return key

    def image_json(row):
        return {
            "image_id": row["id"],
            "width": row["width"],
            "height": row["height"],
            "original_width": row["original_width"],
            "original_height": row["original_height"],
            "transparent": bool(row["transparent"]),
            "resized": row["width"] != row["original_width"]
            or row["height"] != row["original_height"],
            "preview_url": f"/api/images/{row['id']}",
            "expires_at": iso(row["expires"]),
        }

    def queue_available():
        return not start_worker or (background_task() is not None and not background_task().done())

    def background_task():
        return getattr(app.state, "background", None)

    def require_queue():
        if not queue_available():
            raise AppError(503, "WORKER_UNAVAILABLE", "任务处理服务已停止，请重启工作台后重试。")

    def task_json(row):
        parameters = json.loads(row["parameters"] or "{}")
        expired = bool(row["expires"] and row["expires"] <= time.time())
        succeeded = row["status"] == "succeeded" and not expired
        image = app.state.store.query(
            "SELECT width,height FROM images WHERE id=?", (row["image_id"],)
        )
        is_video = row["mode"] == "video"
        result_base = "/api/video-tasks" if is_video else "/api/tasks"
        return {
            "task_id": row["id"],
            "image_id": row["image_id"],
            "mode": row["mode"],
            "media_type": "video" if is_video else "image",
            "source_image_id": row.get("source_image_id"),
            "source_task_id": row.get("source_task_id"),
            "motion_preset": row.get("motion_preset"),
            "duration_seconds": row.get("duration_seconds"),
            "fps": row.get("fps"),
            "stage": row.get("stage"),
            "progress": row.get("progress"),
            "style_id": row["style_id"],
            "preset_version": row["preset_version"],
            "options": json.loads(row["options"] or "{}") if not is_video else None,
            "motion_intensity": parameters.get("motion_intensity", "natural") if is_video else None,
            "anime_strength": parameters.get("anime_strength", "natural")
            if row["mode"] in {"anime", "combined"}
            else None,
            "restoration_strength": parameters.get("restoration_strength", "standard")
            if row["mode"] == "restore"
            else None,
            "status": row["status"],
            "expired": expired,
            "created_at": iso(row["created"]),
            "started_at": iso(row["started"]),
            "finished_at": iso(row["finished"]),
            "expires_at": iso(row["expires"]),
            "width": image[0]["width"] if image else None,
            "height": image[0]["height"] if image else None,
            "result_width": row.get("result_width"),
            "result_height": row.get("result_height"),
            "original_url": f"/api/images/{row['image_id']}" if not expired else None,
            "result_url": f"{result_base}/{row['id']}/result" if succeeded else None,
            "download_url": f"{result_base}/{row['id']}/download" if succeeded else None,
            "poster_url": f"/api/video-tasks/{row['id']}/poster"
            if succeeded and is_video
            else None,
            "error": {
                "code": row["error_code"],
                "message": row["error_message"],
                "request_id": row["request_id"],
            }
            if row["error_code"]
            else None,
        }

    @app.post("/api/session")
    async def session(request: Request, response: Response):
        token = request.cookies.get(COOKIE)
        if not app.state.store.session(token):
            token = app.state.store.new_session()
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="strict",
            secure=settings.cookie_secure,
            max_age=int(settings.retention),
            path="/",
        )
        return {"status": "ready"}

    @app.get("/api/health")
    async def health(response: Response):
        response.headers["X-Manxiang-Instance"] = settings.instance_id
        return {
            "status": "ok" if queue_available() else "degraded",
            "queue_ready": queue_available(),
            "processor_ready": any(s.available for s in app.state.styles.values()),
            "version": "4.0.0",
            "capabilities": {
                "restoration": app.state.restoration_ready,
                "video": app.state.video_ready,
            },
            "video_unavailable_reason": None
            if app.state.video_ready
            else "动态视频引擎尚未就绪，请先运行视频环境安装脚本。",
            "resource_policy": {
                "auto_cleanup": settings.auto_cleanup,
                "retention_seconds": settings.retention,
            },
            "limits": {
                "max_file_bytes": settings.max_file_bytes,
                "max_pixels": settings.max_pixels,
                "max_edge": settings.max_edge,
                "max_queued": settings.max_queued,
            },
        }

    @app.get("/api/styles")
    async def styles():
        return {"items": [s.model_dump() for s in app.state.styles.values()]}

    @app.get("/api/video-presets")
    async def video_presets():
        return {"items": VIDEO_PRESETS, "duration_seconds": [3, 4, 5], "fps": 25, "max_edge": 1280}

    @app.post(
        "/api/images",
        status_code=201,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "multipart/form-data": {
                        "schema": {
                            "type": "object",
                            "required": ["file"],
                            "properties": {"file": {"type": "string", "format": "binary"}},
                        }
                    }
                },
            }
        },
    )
    async def upload(request: Request, session_id=Depends(owner)):
        async with request.form(max_files=1, max_fields=1) as form:
            files = [value for _, value in form.multi_items() if isinstance(value, UploadFile)]
            if len(files) != 1 or not isinstance(form.get("file"), UploadFile):
                raise AppError(400, "INVALID_IMAGE", "请通过 file 字段上传一张图片。")
            data = await files[0].read(settings.max_file_bytes + 1)
            if len(data) > settings.max_file_bytes:
                raise AppError(413, "IMAGE_TOO_LARGE", "单张图片不能超过 10 MiB。")
        # Decoding/resizing runs in a thread to keep health/status endpoints responsive.
        image, original, transparent = await asyncio.to_thread(
            decode_upload, data, settings.max_pixels, settings.max_edge
        )
        row = await asyncio.to_thread(
            app.state.store.add_image, session_id, image, original, transparent
        )
        return image_json(row)

    @app.get("/api/images/{image_id}")
    async def preview(image_id: str, session_id=Depends(owner)):
        data = await asyncio.to_thread(app.state.store.read_image, image_id, session_id)
        return Response(data, media_type="image/png")

    @app.post("/api/tasks", status_code=202)
    async def submit(data: TaskInput, request: Request, session_id=Depends(owner)):
        require_queue()
        style = None
        if data.mode == "restore" and not app.state.restoration_ready:
            raise AppError(
                503, "PROCESSOR_UNAVAILABLE", "老照片清晰化引擎尚未安装，请先完成 AI 环境安装。"
            )
        if data.mode in {"anime", "combined"}:
            style = app.state.styles.get(data.style_id)
            if not style:
                if not app.state.styles:
                    raise AppError(
                        503, "PROCESSOR_UNAVAILABLE", "动漫处理模块暂不可用，可选择仅增强。"
                    )
                raise AppError(422, "INVALID_OPTIONS", "请选择有效的动漫风格。")
            if not style.available:
                raise AppError(503, "PROCESSOR_UNAVAILABLE", "该动漫风格暂不可用，请选择其他风格。")
        return task_json(
            await asyncio.to_thread(
                app.state.store.add_task,
                session_id,
                data,
                style,
                settings.max_queued,
                request.state.request_id,
            )
        )

    @app.get("/api/tasks")
    async def recent(session_id=Depends(owner)):
        return {"items": [task_json(row) for row in app.state.store.recent(session_id)]}

    @app.delete("/api/history", status_code=204)
    async def clear_history(session_id=Depends(owner)):
        await asyncio.to_thread(app.state.store.clear_history, session_id)
        return Response(status_code=204)

    @app.get("/api/tasks/{task_id}")
    async def status(task_id: str, session_id=Depends(owner)):
        return task_json(app.state.store.task(task_id, session_id))

    @app.get("/api/tasks/{task_id}/result")
    async def result(task_id: str, session_id=Depends(owner)):
        task = app.state.store.task(task_id, session_id)
        if task["mode"] == "video":
            return video_response(task_id, session_id)
        data = await asyncio.to_thread(app.state.store.read_result, task_id, session_id)
        return Response(data, media_type="image/png")

    @app.get("/api/tasks/{task_id}/download")
    async def download(task_id: str, session_id=Depends(owner)):
        task = app.state.store.task(task_id, session_id)
        if task["mode"] == "video":
            return video_response(task_id, session_id, attachment=True)
        data = await asyncio.to_thread(app.state.store.read_result, task_id, session_id)
        return Response(
            data,
            media_type="image/png",
            headers={"Content-Disposition": f'attachment; filename="manxiang-{task_id}.png"'},
        )

    @app.delete("/api/tasks/{task_id}", status_code=204)
    async def delete(task_id: str, session_id=Depends(owner)):
        await asyncio.to_thread(app.state.store.delete_task, task_id, session_id)
        return Response(status_code=204)

    def video_response(task_id, session_id, attachment=False):
        path, stat = app.state.store.acquire_video_file(task_id, session_id)
        return VideoFileResponse(
            app.state.store,
            path,
            stat_result=stat,
            media_type="video/mp4",
            filename=f"manxiang-{task_id}.mp4",
            content_disposition_type="attachment" if attachment else "inline",
        )

    @app.post("/api/video-tasks", status_code=202)
    async def submit_video(data: VideoTaskInput, request: Request, session_id=Depends(owner)):
        require_queue()
        if not app.state.video_ready:
            raise AppError(
                503, "PROCESSOR_UNAVAILABLE", "动态视频引擎尚未安装，请先完成视频环境安装。"
            )
        preset = next(item for item in VIDEO_PRESETS if item["id"] == data.motion_preset)
        row = await asyncio.to_thread(
            app.state.store.add_video_task,
            session_id,
            data,
            settings.max_queued,
            request.state.request_id,
            preset["version"],
        )
        return task_json(row)

    @app.get("/api/video-tasks/{task_id}")
    async def video_status(task_id: str, session_id=Depends(owner)):
        return task_json(app.state.store.video_task(task_id, session_id))

    @app.get("/api/video-tasks/{task_id}/result")
    async def video_result(task_id: str, session_id=Depends(owner)):
        return video_response(task_id, session_id)

    @app.get("/api/video-tasks/{task_id}/download")
    async def video_download(task_id: str, session_id=Depends(owner)):
        return video_response(task_id, session_id, attachment=True)

    @app.get("/api/video-tasks/{task_id}/poster")
    async def video_poster(task_id: str, session_id=Depends(owner)):
        data = await asyncio.to_thread(app.state.store.read_poster, task_id, session_id)
        return Response(data, media_type="image/png")

    @app.delete("/api/video-tasks/{task_id}", status_code=204)
    async def video_delete(task_id: str, session_id=Depends(owner)):
        await asyncio.to_thread(app.state.store.delete_task, task_id, session_id, video_only=True)
        return Response(status_code=204)

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        root = settings.frontend_dir.resolve()
        target = (root / path).resolve()
        if path.startswith("api/") or not target.is_relative_to(root):
            raise not_found()
        if target.is_file():
            return FileResponse(target)
        if path and "." in path:
            raise not_found()
        if (root / "index.html").is_file():
            return FileResponse(root / "index.html")
        return JSONResponse(
            {"message": "后端已启动，请先构建 frontend，或通过开发服务器访问工作台。"}
        )

    return app


app = create_app()
