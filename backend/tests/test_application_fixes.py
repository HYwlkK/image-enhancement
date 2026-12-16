import asyncio
import hashlib
import io
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
from conftest import submit, upload
from fastapi.testclient import TestClient
from PIL import Image

from app.ai_runtime import valid_file
from app.main import create_app
from app.processing import decode_upload
from app.video_motion import Motion, apply_motion_intensity


def test_gray16_scan_retains_tones_before_resize():
    levels = np.tile(np.arange(256, dtype=np.uint16) * 257, (32, 1))
    data = io.BytesIO()
    Image.fromarray(levels).save(data, "PNG")
    decoded, _, _ = decode_upload(data.getvalue(), 20_000_000, 1920)
    np.testing.assert_array_equal(
        np.array(decoded)[:, :, 0], np.tile(np.arange(256, dtype=np.uint8), (32, 1))
    )


def test_model_signatures_remain_cached_after_switching_and_invalidate(tmp_path):
    valid_file.cache_clear()
    files = []
    for n in range(66):
        path = tmp_path / (str(n) + ".bin")
        path.write_bytes(str(n).encode())
        st = path.stat()
        files.append(
            (str(path), st.st_mtime_ns, st.st_size, hashlib.sha256(path.read_bytes()).hexdigest())
        )
    for row in files:
        assert valid_file(*row)
    misses = valid_file.cache_info().misses
    for row in files:
        assert valid_file(*row)
    assert valid_file.cache_info().misses == misses
    path = Path(files[0][0])
    path.write_bytes(b"changed")
    st = path.stat()
    assert not valid_file(str(path), st.st_mtime_ns, st.st_size, files[0][3])


def test_clear_history_keeps_queued_and_running_tasks(client, photo):
    image = upload(client, photo)
    done = submit(client, image)
    queued = submit(client, image)
    running = submit(client, image)
    store = client.app.state.store
    store.finish(done, "FAIL", "failure")
    store.execute("UPDATE tasks SET status='running' WHERE id=?", (running,))
    assert client.delete("/api/history").status_code == 204
    ids = {t["task_id"] for t in client.get("/api/tasks").json()["items"]}
    assert ids == {queued, running}
    store.finish(queued)
    assert queued in {t["task_id"] for t in client.get("/api/tasks").json()["items"]}


def test_explicit_delete_removes_interrupted_image_partial(client, photo):
    task = submit(client, upload(client, photo))
    store = client.app.state.store
    partial = store.result_path(task).with_suffix(".partial")
    partial.write_bytes(b"unfinished")
    store.finish(task, "SERVICE_RESTARTED", "failure")
    assert client.delete("/api/tasks/" + task).status_code == 204
    assert not partial.exists()


def test_cleanup_locked_file_keeps_record_for_retry(client, photo, monkeypatch):
    task = submit(client, upload(client, photo))
    store = client.app.state.store
    store.auto_cleanup = True
    store.finish(task, "FAIL", "failure")
    store.execute("UPDATE tasks SET expires=? WHERE id=?", (time.time() - 1, task))
    original = store.remove_outputs
    monkeypatch.setattr(
        store, "remove_outputs", lambda row: (_ for _ in ()).throw(PermissionError("locked"))
    )
    store.cleanup()
    assert store.query("SELECT id FROM tasks WHERE id=?", (task,))
    monkeypatch.setattr(store, "remove_outputs", original)
    store.cleanup()
    assert not store.query("SELECT id FROM tasks WHERE id=?", (task,))


def test_background_queue_continues_after_cleanup_failure(client, photo, monkeypatch):
    task = submit(client, upload(client, photo))
    worker = client.app.state.worker
    worker.settings = replace(worker.settings, auto_cleanup=True, cleanup_interval=0)
    monkeypatch.setattr(
        worker.store, "cleanup", lambda: (_ for _ in ()).throw(PermissionError("locked"))
    )

    async def complete(row):
        worker.store.finish(row["id"])
        worker.stopped = True

    monkeypatch.setattr(worker, "perform", complete)
    client.portal.call(worker.run)
    assert client.get("/api/tasks/" + task).json()["status"] == "succeeded"


def test_stopped_queue_is_visible_and_rejects_new_tasks(settings, tmp_path, photo):
    with TestClient(create_app(replace(settings, models_dir=tmp_path))) as client:
        client.post("/api/session")
        image = upload(client, photo)

        async def stop():
            task = client.app.state.background
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        client.portal.call(stop)
        health = client.get("/api/health").json()
        assert health["status"] == "degraded" and not health["queue_ready"]
        response = client.post(
            "/api/tasks", json={"image_id": image, "mode": "enhance", "style_id": None}
        )
        assert (
            response.status_code == 503 and response.json()["error"]["code"] == "WORKER_UNAVAILABLE"
        )


def test_task_strengths_round_trip_and_invalid_modes(client, photo):
    image = upload(client, photo)
    client.app.state.restoration_ready = True
    client.app.state.video_ready = True
    client.app.state.styles["anime_hd"].available = True
    rows = [
        ("/api/tasks", {"image_id": image, "anime_strength": "gentle"}, "anime_strength", "gentle"),
        (
            "/api/tasks",
            {
                "image_id": image,
                "mode": "restore",
                "style_id": None,
                "restoration_strength": "strong",
            },
            "restoration_strength",
            "strong",
        ),
        (
            "/api/video-tasks",
            {"source_image_id": image, "motion_intensity": "vivid"},
            "motion_intensity",
            "vivid",
        ),
    ]
    for endpoint, body, key, expected in rows:
        r = client.post(endpoint, json=body)
        assert r.status_code == 202, r.text
        task = r.json()
        assert task[key] == expected
        assert client.get(endpoint + "/" + task["task_id"]).json()[key] == expected
    assert (
        client.post(
            "/api/tasks",
            json={
                "image_id": image,
                "mode": "enhance",
                "style_id": None,
                "anime_strength": "vivid",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/video-tasks", json={"source_image_id": image, "motion_intensity": "huge"}
        ).status_code
        == 422
    )


def test_motion_intensity_changes_pose_preserves_blink():
    m = Motion(blink=1, smile=0.7, yaw=9, pitch=3)
    gentle = apply_motion_intensity(m, "gentle")
    vivid = apply_motion_intensity(m, "vivid")
    assert gentle.blink == vivid.blink == 1
    assert 0 < gentle.yaw < m.yaw < vivid.yaw
    assert 0 < gentle.smile < m.smile < vivid.smile
    assert apply_motion_intensity(m, "vivid", safety=0.75).yaw < vivid.yaw
