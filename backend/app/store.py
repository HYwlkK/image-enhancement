import hashlib
import io
import json
import logging
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from uuid import uuid4

from PIL import Image

from .errors import AppError, not_found

logger = logging.getLogger("manxiang")
ACTIVE = ("queued", "running")


def session_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, directory: Path, retention: float, auto_cleanup: bool = False):
        self.directory = directory
        self.retention = retention
        self.auto_cleanup = auto_cleanup
        (directory / "images").mkdir(parents=True, exist_ok=True)
        (directory / "results").mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.file_readers = {}
        self.pending_deletions = set()
        self.db = sqlite3.connect(directory / "metadata.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, touched REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY, session TEXT NOT NULL, width INTEGER, height INTEGER,
                original_width INTEGER, original_height INTEGER, transparent INTEGER,
                created REAL, expires REAL);
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, image_id TEXT NOT NULL REFERENCES images(id),
                session TEXT NOT NULL, mode TEXT, style_id TEXT, preset_version TEXT,
                options TEXT, parameters TEXT, status TEXT, created REAL,
                started REAL, finished REAL, expires REAL, error_code TEXT,
                error_message TEXT, request_id TEXT, hidden INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS task_owner ON tasks(session, created DESC);
            CREATE INDEX IF NOT EXISTS task_queue ON tasks(status, created);
        """)
        columns = {row["name"] for row in self.query("PRAGMA table_info(tasks)")}
        task_columns = {
            "result_width": "INTEGER",
            "result_height": "INTEGER",
            "source_task_id": "TEXT",
            "source_image_id": "TEXT",
            "motion_preset": "TEXT",
            "duration_seconds": "REAL",
            "fps": "REAL",
            "stage": "TEXT",
            "progress": "INTEGER",
        }
        for name, column_type in task_columns.items():
            if name not in columns:
                self.execute(f"ALTER TABLE tasks ADD COLUMN {name} {column_type}")

    def query(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def execute(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args).rowcount

    def session(self, token: str | None):
        if token and len(token) == 43:
            key = session_hash(token)
            if self.execute("UPDATE sessions SET touched=? WHERE id=?", (time.time(), key)):
                return key
        return None

    def new_session(self):
        token = secrets.token_urlsafe(32)
        self.execute("INSERT INTO sessions VALUES (?,?)", (session_hash(token), time.time()))
        return token

    def image_path(self, image_id: str):
        if not self.valid_id(image_id):
            raise not_found()
        return self.directory / "images" / (image_id + ".png")

    def result_path(self, task_id: str):
        if not self.valid_id(task_id):
            raise not_found()
        rows = self.query("SELECT mode FROM tasks WHERE id=?", (task_id,))
        suffix = ".mp4" if rows and rows[0]["mode"] == "video" else ".png"
        return self.directory / "results" / (task_id + suffix)

    def poster_path(self, task_id: str):
        if not self.valid_id(task_id):
            raise not_found()
        return self.directory / "results" / (task_id + ".poster.png")

    def video_status_path(self, task_id: str):
        if not self.valid_id(task_id):
            raise not_found()
        return self.directory / "results" / (task_id + ".status.json")

    @staticmethod
    def valid_id(value):
        from uuid import UUID

        try:
            return str(UUID(value)) == value
        except (ValueError, TypeError, AttributeError):
            return False

    def add_image(self, owner, image, original, transparent):
        with self.lock:
            return self._add_image(owner, image, original, transparent)

    def _add_image(self, owner, image, original, transparent):
        identifier = str(uuid4())
        now = time.time()
        target = self.image_path(identifier)
        try:
            image.save(target, "PNG", compress_level=3)
            self.execute(
                "INSERT INTO images VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    identifier,
                    owner,
                    *image.size,
                    *original,
                    int(transparent),
                    now,
                    now + self.retention,
                ),
            )
        except Exception:
            if self.auto_cleanup:
                target.unlink(missing_ok=True)
            raise
        return self.image(identifier, owner)

    def read_image(self, identifier, owner):
        with self.lock:
            self.image(identifier, owner)
            try:
                return self.image_path(identifier).read_bytes()
            except FileNotFoundError:
                raise not_found() from None

    def read_result(self, identifier, owner):
        with self.lock:
            task = self.task(identifier, owner)
            if task["status"] in ACTIVE:
                raise AppError(409, "TASK_BUSY", "任务尚未完成，请等待处理结束。")
            if task["status"] != "succeeded":
                raise not_found()
            try:
                return self.result_path(identifier).read_bytes()
            except FileNotFoundError:
                raise not_found() from None

    def image(self, identifier, owner):
        rows = self.query("SELECT * FROM images WHERE id=? AND session=?", (identifier, owner))
        if not rows:
            raise not_found()
        row = dict(rows[0])
        if row["expires"] <= time.time() and not self.query(
            "SELECT id FROM tasks WHERE image_id=? AND (status IN ('queued','running') OR expires>?)",
            (identifier, time.time()),
        ):
            raise not_found()
        if not self.image_path(identifier).is_file():
            raise not_found()
        return row

    def add_task(self, owner, data, style, max_queued, request_id):
        with self.lock:
            self.image(data.image_id, owner)
            if (
                self.query("SELECT count(*) AS n FROM tasks WHERE status='queued'")[0]["n"]
                >= max_queued
            ):
                raise AppError(429, "QUEUE_FULL", "排队人数已达上限，请稍后再试。")
            identifier = str(uuid4())
            self.execute(
                """INSERT INTO tasks
                (id,image_id,session,mode,style_id,preset_version,options,parameters,status,created,request_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    identifier,
                    data.image_id,
                    owner,
                    data.mode,
                    data.style_id,
                    style.preset_version if style else None,
                    data.options.model_dump_json(),
                    json.dumps(
                        {
                            **(style.parameters.model_dump() if style else {}),
                            "anime_strength": data.anime_strength,
                            "restoration_strength": data.restoration_strength,
                        }
                    ),
                    "queued",
                    time.time(),
                    request_id,
                ),
            )
            return self.task(identifier, owner)

    def add_video_task(self, owner, data, max_queued, request_id, preset_version):
        with self.lock:
            if (
                self.query("SELECT count(*) AS n FROM tasks WHERE status='queued'")[0]["n"]
                >= max_queued
            ):
                raise AppError(429, "QUEUE_FULL", "排队人数已达上限，请稍后再试。")
            snapshot = None
            if data.source_task_id:
                source_task = self.task(data.source_task_id, owner)
                if source_task["mode"] == "video" or source_task["status"] != "succeeded":
                    raise AppError(
                        409, "SOURCE_UNAVAILABLE", "请选择已完成的图片任务作为视频源图。"
                    )
                source_bytes = self.read_result(data.source_task_id, owner)
                try:
                    with Image.open(io.BytesIO(source_bytes)) as decoded:
                        image = decoded.convert("RGB")
                except (OSError, ValueError):
                    raise AppError(
                        409, "SOURCE_UNAVAILABLE", "源图片结果无法读取，请重新生成图片。"
                    ) from None
                snapshot = self._add_image(owner, image, image.size, False)
                image_id = snapshot["id"]
            else:
                image_id = data.source_image_id
                self.image(image_id, owner)
            identifier = str(uuid4())
            try:
                self.execute(
                    """INSERT INTO tasks
                    (id,image_id,session,mode,style_id,preset_version,options,parameters,status,
                     created,request_id,source_task_id,source_image_id,motion_preset,duration_seconds,
                     fps,stage,progress)
                    VALUES (?,?,?,'video',NULL,?,?,?,'queued',?,?,?,?,?,?,25,'queued',0)""",
                    (
                        identifier,
                        image_id,
                        owner,
                        preset_version,
                        json.dumps(
                            {
                                "motion_preset": data.motion_preset,
                                "duration_seconds": data.duration_seconds,
                            }
                        ),
                        json.dumps({"motion_intensity": data.motion_intensity}),
                        time.time(),
                        request_id,
                        data.source_task_id,
                        image_id,
                        data.motion_preset,
                        data.duration_seconds,
                    ),
                )
            except Exception:
                if snapshot:
                    self.drop_unreferenced_image(image_id)
                raise
            return self.task(identifier, owner)

    def video_task(self, identifier, owner):
        task = self.task(identifier, owner)
        if task["mode"] != "video":
            raise not_found()
        return task

    def acquire_video_file(self, identifier, owner):
        with self.lock:
            task = self.video_task(identifier, owner)
            if task["status"] in ACTIVE:
                raise AppError(409, "TASK_BUSY", "视频尚未完成，请等待处理结束。")
            if task["status"] != "succeeded":
                raise not_found()
            path = self.result_path(identifier)
            try:
                stat = path.stat()
            except FileNotFoundError:
                raise not_found() from None
            self.file_readers[path] = self.file_readers.get(path, 0) + 1
            return path, stat

    def release_video_file(self, path):
        with self.lock:
            readers = self.file_readers[path] - 1
            if readers:
                self.file_readers[path] = readers
            else:
                del self.file_readers[path]
                if path in self.pending_deletions:
                    path.unlink(missing_ok=True)
                    self.pending_deletions.remove(path)

    def read_poster(self, identifier, owner):
        with self.lock:
            task = self.video_task(identifier, owner)
            if task["status"] != "succeeded":
                raise not_found()
            try:
                return self.poster_path(identifier).read_bytes()
            except FileNotFoundError:
                raise not_found() from None

    def remove_outputs(self, task):
        output = self.result_path(task["id"])
        if self.file_readers.get(output):
            self.pending_deletions.add(output)
        else:
            output.unlink(missing_ok=True)
        output.with_suffix(".partial").unlink(missing_ok=True)
        if task["mode"] == "video":
            self.poster_path(task["id"]).unlink(missing_ok=True)
            self.video_status_path(task["id"]).unlink(missing_ok=True)
            self.video_status_path(task["id"]).with_suffix(".status-partial").unlink(
                missing_ok=True
            )
            output.with_suffix(".partial.mp4").unlink(missing_ok=True)

    def task(self, identifier, owner):
        rows = self.query("SELECT * FROM tasks WHERE id=? AND session=?", (identifier, owner))
        if not rows:
            raise not_found()
        row = dict(rows[0])
        if row["expires"] and row["expires"] <= time.time():
            raise not_found()
        return row

    def finish(self, identifier, code=None, message=None, result_size=None, video_metadata=None):
        now = time.time()
        with self.lock:
            self.execute(
                """UPDATE tasks SET status=?, finished=?, expires=?, error_code=?, error_message=?
                WHERE id=? AND status IN ('running','queued')""",
                (
                    "failed" if code else "succeeded",
                    now,
                    now + self.retention,
                    code,
                    message,
                    identifier,
                ),
            )
            self.execute(
                """UPDATE images SET expires=max(expires,?) WHERE id=(
                SELECT image_id FROM tasks WHERE id=?)""",
                (now + self.retention, identifier),
            )
            if result_size is not None and code is None:
                self.execute(
                    "UPDATE tasks SET result_width=?,result_height=? WHERE id=?",
                    (*result_size, identifier),
                )
            self.execute(
                "UPDATE tasks SET stage=?,progress=CASE WHEN ? IS NULL THEN 100 ELSE progress END WHERE id=? AND mode='video'",
                ("failed" if code else "complete", code, identifier),
            )
            if video_metadata is not None and code is None:
                self.execute(
                    "UPDATE tasks SET fps=?,duration_seconds=? WHERE id=? AND mode='video'",
                    (video_metadata["fps"], video_metadata["duration_seconds"], identifier),
                )

    def recover(self):
        for row in self.query("SELECT id,mode FROM tasks WHERE status IN ('queued','running')"):
            if self.auto_cleanup:
                try:
                    self.remove_outputs(row)
                except OSError as error:
                    logger.warning("Recovery cleanup deferred type=%s", type(error).__name__)
            self.finish(row["id"], "SERVICE_RESTARTED", "服务已重启，请重新提交处理。")
        if self.auto_cleanup:
            for partial in (self.directory / "results").glob("*.partial"):
                try:
                    partial.unlink(missing_ok=True)
                except OSError as error:
                    logger.warning("Partial cleanup deferred type=%s", type(error).__name__)

    def recent(self, owner):
        return [
            dict(row)
            for row in self.query(
                """SELECT * FROM tasks
            WHERE session=? AND hidden=0 ORDER BY created DESC LIMIT 10""",
                (owner,),
            )
        ]

    def clear_history(self, owner):
        self.execute(
            "UPDATE tasks SET hidden=1 WHERE session=? AND status NOT IN ('queued','running')",
            (owner,),
        )

    def delete_task(self, identifier, owner, video_only=False):
        with self.lock:
            # A confirmed deletion must also work for expired records.
            rows = self.query("SELECT * FROM tasks WHERE id=? AND session=?", (identifier, owner))
            if not rows:
                raise not_found()
            task = dict(rows[0])
            if video_only and task["mode"] != "video":
                raise not_found()
            if task["status"] in ACTIVE:
                raise AppError(409, "TASK_BUSY", "任务仍在排队或处理中，请完成后再删除。")
            self.remove_outputs(task)
            self.execute("DELETE FROM tasks WHERE id=?", (identifier,))
            self.drop_unreferenced_image(task["image_id"])

    def drop_unreferenced_image(self, identifier):
        if not self.query("SELECT id FROM tasks WHERE image_id=?", (identifier,)):
            self.image_path(identifier).unlink(missing_ok=True)
            self.execute("DELETE FROM images WHERE id=?", (identifier,))

    def cleanup(self):
        if not self.auto_cleanup:
            return
        with self.lock:
            now = time.time()
            for row in self.query("SELECT id,image_id,mode FROM tasks WHERE expires<=?", (now,)):
                try:
                    self.remove_outputs(row)
                except OSError as error:
                    logger.warning("Task cleanup deferred type=%s", type(error).__name__)
                    continue
                self.execute("DELETE FROM tasks WHERE id=?", (row["id"],))
            for row in self.query("SELECT id FROM images WHERE expires<=?", (now,)):
                try:
                    self.drop_unreferenced_image(row["id"])
                except OSError as error:
                    logger.warning("Image cleanup deferred type=%s", type(error).__name__)
            self.execute(
                """DELETE FROM sessions WHERE touched<?
                AND id NOT IN (SELECT session FROM tasks)
                AND id NOT IN (SELECT session FROM images)""",
                (now - self.retention,),
            )
            # Remove leftovers from interrupted uploads/results after restart.
            for folder, table in (("images", "images"), ("results", "tasks")):
                known = {r["id"] for r in self.query(f"SELECT id FROM {table}")}
                for path in (self.directory / folder).iterdir():
                    identifier = path.name.split(".", 1)[0]
                    if (
                        self.valid_id(identifier)
                        and identifier not in known
                        and path.suffix in {".png", ".mp4", ".json", ".partial", ".status-partial"}
                        and not self.file_readers.get(path)
                    ):
                        try:
                            path.unlink(missing_ok=True)
                        except OSError as error:
                            logger.warning("Orphan cleanup deferred type=%s", type(error).__name__)

    def close(self):
        self.db.close()
