import io
import json
import sqlite3
import time
from dataclasses import replace
from uuid import uuid4

import cv2
import numpy as np
import pytest
from conftest import submit, upload
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.store import Store


@pytest.fixture
def video_client(client):
    client.app.state.video_ready = True
    return client


def submit_video(client, image_id=None, **options):
    if image_id is not None:
        options["source_image_id"] = image_id
    response = client.post("/api/video-tasks", json=options)
    assert response.status_code == 202, response.text
    return response.json()


def finish_video(client, task):
    store = client.app.state.store
    data = b"video-range-response" * 64
    store.result_path(task["task_id"]).write_bytes(data)
    Image.new("RGB", (160, 100), "red").save(store.poster_path(task["task_id"]), "PNG")
    store.finish(
        task["task_id"],
        result_size=(160, 100),
        video_metadata={"fps": 25, "duration_seconds": task["duration_seconds"]},
    )
    return data


def test_video_presets_readiness_and_validation(video_client, photo):
    health = video_client.get("/api/health").json()
    assert health["capabilities"]["video"] is True
    assert health["video_unavailable_reason"] is None
    presets = video_client.get("/api/video-presets").json()
    assert [item["id"] for item in presets["items"]] == [
        "revive",
        "glance",
        "blink",
        "smile",
        "turn",
    ]
    assert [item["name"] for item in presets["items"][:2]] == ["老照片复活", "回眸一笑"]
    assert {item["version"] for item in presets["items"]} == {"2.1.0"}
    assert presets["duration_seconds"] == [3, 4, 5]
    image = upload(video_client, photo)
    invalid = [
        {},
        {"source_image_id": image, "source_task_id": str(uuid4())},
        {"source_image_id": image, "duration_seconds": 100},
        {"source_image_id": image, "motion_preset": "../../model"},
        {"source_image_id": image, "model_path": "private"},
    ]
    for body in invalid:
        assert video_client.post("/api/video-tasks", json=body).status_code == 422
    assert video_client.get("/api/tasks").json()["items"] == []
    video_client.app.state.video_ready = False
    rejected = video_client.post("/api/video-tasks", json={"source_image_id": image})
    assert rejected.status_code == 503
    assert not video_client.app.state.store.query("SELECT id FROM tasks")


def test_video_defaults_and_old_preset_history(video_client, photo):
    image = upload(video_client, photo)
    store = video_client.app.state.store
    old = submit_video(video_client, image, motion_preset="blink", duration_seconds=4)
    store.execute("UPDATE tasks SET preset_version='1.0.0' WHERE id=?", (old["task_id"],))
    original_file = finish_video(video_client, old)
    current = submit_video(video_client, image)
    assert current["motion_preset"] == "revive" and current["duration_seconds"] == 5
    assert current["preset_version"] == "2.1.0"
    history = {t["task_id"]: t for t in video_client.get("/api/tasks").json()["items"]}
    saved = history[old["task_id"]]
    assert saved["preset_version"] == "1.0.0"
    assert saved["motion_preset"] == "blink" and saved["duration_seconds"] == 4
    assert video_client.get(saved["result_url"]).content == original_file


def test_video_queue_history_range_and_owner(video_client, photo):
    image = upload(video_client, photo)
    task = submit_video(video_client, image)
    identifier = task["task_id"]
    assert task["media_type"] == "video" and task["mode"] == "video"
    assert task["stage"] == "queued" and task["progress"] == 0
    assert task["result_url"] is None and task["poster_url"] is None
    assert video_client.get(f"/api/video-tasks/{identifier}/result").status_code == 409
    assert video_client.delete(f"/api/video-tasks/{identifier}").status_code == 409
    data = finish_video(video_client, task)
    task = video_client.get(f"/api/video-tasks/{identifier}").json()
    assert task["progress"] == 100 and task["stage"] == "complete"
    assert video_client.get("/api/tasks").json()["items"][0] == task
    response = video_client.get(task["result_url"], headers={"range": "bytes=7-25"})
    assert response.status_code == 206 and response.content == data[7:26]
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["content-range"] == f"bytes 7-25/{len(data)}"
    assert "media-src 'self'" in response.headers["content-security-policy"]
    assert video_client.get(task["poster_url"]).headers["content-type"] == "image/png"
    download = video_client.get(task["download_url"])
    assert download.content == data and ".mp4" in download.headers["content-disposition"]
    assert video_client.get(f"/api/tasks/{identifier}/result").content == data
    assert video_client.app.state.store.file_readers == {}
    cookie = video_client.cookies.get("manxiang_session")
    video_client.cookies.clear()
    video_client.post("/api/session")
    for path in [
        f"/api/video-tasks/{identifier}",
        task["result_url"],
        task["download_url"],
        task["poster_url"],
    ]:
        assert video_client.get(path).status_code == 404
    assert video_client.delete(f"/api/video-tasks/{identifier}").status_code == 404
    assert video_client.post("/api/video-tasks", json={"source_image_id": image}).status_code == 404
    video_client.cookies.clear()
    video_client.cookies.set("manxiang_session", cookie)
    assert (
        video_client.get(task["result_url"], headers={"range": "bytes=999999-"}).status_code == 416
    )
    assert video_client.app.state.store.file_readers == {}


def test_video_source_result_snapshot_survives_source_deletion(video_client, photo):
    store = video_client.app.state.store
    image = upload(video_client, photo)
    source_task = submit(video_client, image)
    Image.new("RGB", (320, 200), "#ab4731").save(store.result_path(source_task), "PNG")
    source_bytes = store.result_path(source_task).read_bytes()
    store.finish(source_task, result_size=(320, 200))
    video = submit_video(video_client, source_task_id=source_task, motion_preset="smile")
    assert video["source_task_id"] == source_task
    assert video["image_id"] != image
    assert store.image_path(video["image_id"]).read_bytes() != photo
    assert (
        np.array(Image.open(io.BytesIO(source_bytes))).tolist()
        == np.array(Image.open(store.image_path(video["image_id"]))).tolist()
    )
    assert video_client.delete(f"/api/tasks/{source_task}").status_code == 204
    assert video_client.get(video["original_url"]).status_code == 200
    store.finish(video["task_id"], "FAIL", "Controlled failure")
    retry = submit_video(video_client, video["image_id"], motion_preset="turn")
    assert retry["task_id"] != video["task_id"]
    assert video_client.delete(f"/api/video-tasks/{video['task_id']}").status_code == 204
    assert video_client.get(retry["original_url"]).status_code == 200


def test_video_rejects_unfinished_expired_foreign_and_video_source(video_client, photo):
    image = upload(video_client, photo)
    source_task = submit(video_client, image)
    assert (
        video_client.post("/api/video-tasks", json={"source_task_id": source_task}).status_code
        == 409
    )
    task = submit_video(video_client, image)
    finish_video(video_client, task)
    assert (
        video_client.post("/api/video-tasks", json={"source_task_id": task["task_id"]}).status_code
        == 409
    )
    store = video_client.app.state.store
    store.finish(source_task, "FAIL", "Failure")
    store.execute("UPDATE tasks SET expires=? WHERE id=?", (time.time() - 1, source_task))
    assert (
        video_client.post("/api/video-tasks", json={"source_task_id": source_task}).status_code
        == 404
    )
    image_task = submit(video_client, image)
    store.finish(image_task, "FAIL", "Failure")
    assert video_client.get(f"/api/video-tasks/{image_task}").status_code == 404
    assert video_client.delete(f"/api/video-tasks/{image_task}").status_code == 404
    assert video_client.get(f"/api/tasks/{image_task}").status_code == 200


def test_video_shares_bounded_queue_with_images(video_client, photo):
    image = upload(video_client, photo)
    for _ in range(4):
        submit(video_client, image)
    submit_video(video_client, image)
    assert video_client.post("/api/video-tasks", json={"source_image_id": image}).status_code == 429
    assert (
        video_client.post(
            "/api/tasks", json={"image_id": image, "mode": "enhance", "style_id": None}
        ).status_code
        == 429
    )
    assert len(video_client.app.state.store.query("SELECT id FROM tasks")) == 5


def test_video_delete_during_playback_keeps_file_until_reader_releases(video_client, photo):
    image = upload(video_client, photo)
    task = submit_video(video_client, image)
    identifier = task["task_id"]
    finish_video(video_client, task)
    store = video_client.app.state.store
    path, _ = store.acquire_video_file(
        identifier, store.session(video_client.cookies.get("manxiang_session"))
    )
    assert video_client.delete(f"/api/video-tasks/{identifier}").status_code == 204
    assert path.is_file()
    assert not store.poster_path(identifier).exists()
    assert video_client.get(f"/api/video-tasks/{identifier}/result").status_code == 404
    store.release_video_file(path)
    assert not path.exists() and not store.pending_deletions


def test_video_restart_and_expiry_keep_outputs(settings, photo):
    with TestClient(create_app(settings, start_worker=False)) as first:
        first.post("/api/session")
        first.app.state.video_ready = True
        image = upload(first, photo)
        task = submit_video(first, image)
        store = first.app.state.store
        output = store.result_path(task["task_id"])
        output.write_bytes(b"interrupted")
        partial = output.with_suffix(".partial.mp4")
        partial.write_bytes(b"partial")
        cookie = first.cookies.get("manxiang_session")
    with TestClient(create_app(settings, start_worker=False)) as second:
        second.cookies.set("manxiang_session", cookie)
        row = second.get(f"/api/video-tasks/{task['task_id']}").json()
        assert row["status"] == "failed" and row["error"]["code"] == "SERVICE_RESTARTED"
        assert row["stage"] == "failed"
        store = second.app.state.store
        store.execute("UPDATE tasks SET expires=? WHERE id=?", (time.time() - 1, task["task_id"]))
        store.cleanup()
        assert output.read_bytes() == b"interrupted" and partial.read_bytes() == b"partial"
        assert second.delete(f"/api/video-tasks/{task['task_id']}").status_code == 204
        assert not output.exists() and not partial.exists()


def test_video_database_upgrade_preserves_legacy_image_result(tmp_path):
    directory = tmp_path / "legacy"
    directory.mkdir()
    db = sqlite3.connect(directory / "metadata.sqlite3")
    db.executescript("""
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY, image_id TEXT, session TEXT, mode TEXT, style_id TEXT,
            preset_version TEXT, options TEXT, parameters TEXT, status TEXT, created REAL,
            started REAL, finished REAL, expires REAL, error_code TEXT, error_message TEXT,
            request_id TEXT, hidden INTEGER DEFAULT 0);
    """)
    identifier = str(uuid4())
    db.execute("INSERT INTO tasks(id,mode,status) VALUES (?,'enhance','succeeded')", (identifier,))
    db.commit()
    db.close()
    store = Store(directory, 86400)
    try:
        assert store.result_path(identifier).suffix == ".png"
        columns = {row["name"] for row in store.query("PRAGMA table_info(tasks)")}
        assert {"motion_preset", "source_task_id", "fps", "result_width"} <= columns
        assert (
            store.query("SELECT mode FROM tasks WHERE id=?", (identifier,))[0]["mode"] == "enhance"
        )
    finally:
        store.close()


@pytest.mark.parametrize("outcome", ["success", "no_face", "weak", "frozen", "invalid"])
def test_video_worker_validates_frames_and_reports_engine_errors(
    video_client, photo, monkeypatch, outcome
):
    store = video_client.app.state.store
    task = submit_video(
        video_client, upload(video_client, photo), motion_preset="glance", duration_seconds=3
    )
    identifier = task["task_id"]
    monkeypatch.setattr("app.worker.checked_video_assets", lambda root: root)
    engine_errors = {"no_face": "FACE_NOT_FOUND", "weak": "VIDEO_MOTION_WEAK"}

    class FinishedProcess:
        def __init__(self, command, **kwargs):
            assert "app.video_runner" in command
            assert command[command.index("--preset") + 1] == "glance"
            assert command[command.index("--duration") + 1] == "3"
            if outcome in engine_errors:
                store.video_status_path(identifier).write_text(
                    json.dumps({"error_code": engine_errors[outcome]}), "utf-8"
                )
            elif outcome == "invalid":
                store.result_path(identifier).write_bytes(b"broken")
            else:
                output = cv2.VideoWriter(
                    str(store.result_path(identifier)),
                    cv2.VideoWriter_fourcc(*"mp4v"),
                    25,
                    (160, 100),
                )
                assert output.isOpened()
                for index in range(75):
                    level = 140 if outcome == "success" and 35 <= index <= 40 else 0
                    output.write(np.full((100, 160, 3), level, dtype=np.uint8))
                output.release()
                Image.new("RGB", (160, 100), "red").save(store.poster_path(identifier), "PNG")

        def poll(self):
            return 1 if outcome in engine_errors else 0

        def wait(self, timeout=None):
            return self.poll()

    monkeypatch.setattr("app.worker.subprocess.Popen", FinishedProcess)
    row = dict(store.query("SELECT * FROM tasks WHERE id=?", (identifier,))[0])
    video_client.portal.call(video_client.app.state.worker.perform, row)
    result = video_client.get(f"/api/video-tasks/{identifier}").json()
    assert result["motion_preset"] == "glance" and result["preset_version"] == "2.1.0"
    if outcome == "success":
        assert result["status"] == "succeeded" and result["duration_seconds"] == 3
        assert result["fps"] == 25 and result["progress"] == 100
        assert video_client.get(result["result_url"]).status_code == 200
    else:
        assert result["status"] == "failed" and result["result_url"] is None
        expected = {
            **engine_errors,
            "frozen": "VIDEO_MOTION_WEAK",
            "invalid": "VIDEO_INVALID_OUTPUT",
        }[outcome]
        assert result["error"]["code"] == expected
        if expected == "VIDEO_MOTION_WEAK":
            assert "面部动作" in result["error"]["message"]
            assert video_client.get(f"/api/video-tasks/{identifier}/result").status_code == 404


def test_video_worker_timeout_uses_separate_budget(video_client, photo, monkeypatch):
    store = video_client.app.state.store
    task = submit_video(video_client, upload(video_client, photo))
    worker = video_client.app.state.worker
    worker.settings = replace(worker.settings, video_run_timeout=0, ai_run_timeout=600)
    monkeypatch.setattr("app.worker.checked_video_assets", lambda root: root)

    class RunningProcess:
        stopped = False

        def __init__(self, *args, **kwargs):
            pass

        def poll(self):
            return 0 if self.stopped else None

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr("app.worker.subprocess.Popen", RunningProcess)
    monkeypatch.setattr(worker, "stop_process", lambda: setattr(worker.process, "stopped", True))
    row = dict(store.query("SELECT * FROM tasks WHERE id=?", (task["task_id"],))[0])
    video_client.portal.call(worker.perform, row)
    result = video_client.get(f"/api/video-tasks/{task['task_id']}").json()
    assert result["status"] == "failed" and result["error"]["code"] == "PROCESSING_TIMEOUT"
    assert result["result_url"] is None
