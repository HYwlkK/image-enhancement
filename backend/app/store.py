import hashlib
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from uuid import uuid4

from .errors import AppError, not_found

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
        for name in ("result_width", "result_height"):
            if name not in columns:
                self.execute(f"ALTER TABLE tasks ADD COLUMN {name} INTEGER")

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
        return self.directory / "results" / (task_id + ".png")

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
                    style.parameters.model_dump_json() if style else None,
                    "queued",
                    time.time(),
                    request_id,
                ),
            )
            return self.task(identifier, owner)

    def task(self, identifier, owner):
        rows = self.query("SELECT * FROM tasks WHERE id=? AND session=?", (identifier, owner))
        if not rows:
            raise not_found()
        row = dict(rows[0])
        if row["expires"] and row["expires"] <= time.time():
            raise not_found()
        return row

    def finish(self, identifier, code=None, message=None, result_size=None):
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

    def recover(self):
        for row in self.query("SELECT id FROM tasks WHERE status IN ('queued','running')"):
            if self.auto_cleanup:
                self.result_path(row["id"]).unlink(missing_ok=True)
            self.finish(row["id"], "SERVICE_RESTARTED", "服务已重启，请重新提交处理。")
        if self.auto_cleanup:
            for partial in (self.directory / "results").glob("*.partial"):
                partial.unlink(missing_ok=True)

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
        self.execute("UPDATE tasks SET hidden=1 WHERE session=?", (owner,))

    def delete_task(self, identifier, owner):
        with self.lock:
            # A confirmed deletion must also work for expired records.
            rows = self.query("SELECT * FROM tasks WHERE id=? AND session=?", (identifier, owner))
            if not rows:
                raise not_found()
            task = dict(rows[0])
            if task["status"] in ACTIVE:
                raise AppError(409, "TASK_BUSY", "任务仍在排队或处理中，请完成后再删除。")
            self.result_path(identifier).unlink(missing_ok=True)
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
            for row in self.query("SELECT id,image_id FROM tasks WHERE expires<=?", (now,)):
                self.result_path(row["id"]).unlink(missing_ok=True)
                self.execute("DELETE FROM tasks WHERE id=?", (row["id"],))
            for row in self.query("SELECT id FROM images WHERE expires<=?", (now,)):
                self.drop_unreferenced_image(row["id"])
            self.execute(
                """DELETE FROM sessions WHERE touched<?
                AND id NOT IN (SELECT session FROM tasks)
                AND id NOT IN (SELECT session FROM images)""",
                (now - self.retention,),
            )
            # Remove leftovers from interrupted uploads/results after restart.
            for folder, table in (("images", "images"), ("results", "tasks")):
                known = {r["id"] for r in self.query(f"SELECT id FROM {table}")}
                for path in (self.directory / folder).glob("*.png"):
                    if path.stem not in known:
                        path.unlink(missing_ok=True)

    def close(self):
        self.db.close()
