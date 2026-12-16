import time
from pathlib import Path
from uuid import uuid4

from conftest import submit, upload
from fastapi.testclient import TestClient

from app.main import create_app


def test_restart_and_expiry_keep_files_until_confirmation(settings, photo, monkeypatch):
    with TestClient(create_app(settings, start_worker=False)) as first:
        first.post("/api/session")
        image = upload(first, photo)
        task = submit(first, image)
        store = first.app.state.store
        output = store.result_path(task)
        output.write_bytes(b"interrupted output")
        partial = output.with_suffix(".partial")
        partial.write_bytes(b"partial output")
        orphan = settings.data_dir / "images" / f"{uuid4()}.png"
        orphan.write_bytes(b"unregistered output")
        store.execute("UPDATE images SET expires=? WHERE id=?", (time.time() - 1, image))
        original_path = store.image_path(image)
        original_bytes = original_path.read_bytes()

    def disallow_unlink(*args, **kwargs):
        raise AssertionError("Restart or automatic cleanup attempted file deletion")

    monkeypatch.setattr(Path, "unlink", disallow_unlink)
    with TestClient(create_app(settings, start_worker=False)) as second:
        store = second.app.state.store
        assert not second.get("/api/health").json()["resource_policy"]["auto_cleanup"]
        assert (
            store.query("SELECT status,error_code FROM tasks WHERE id=?", (task,))[0]["error_code"]
            == "SERVICE_RESTARTED"
        )
        store.execute("UPDATE tasks SET expires=? WHERE id=?", (time.time() - 1, task))
        store.execute("UPDATE images SET expires=? WHERE id=?", (time.time() - 1, image))
        store.cleanup()
        assert original_path.read_bytes() == original_bytes
        assert output.read_bytes() == b"interrupted output"
        assert partial.read_bytes() == b"partial output"
        assert orphan.read_bytes() == b"unregistered output"


def test_expired_record_deletion_requires_owner_and_explicit_request(client, photo, monkeypatch):
    image = upload(client, photo)
    task = submit(client, image)
    store = client.app.state.store
    store.finish(task, "FAIL", "Controlled failure")
    store.execute("UPDATE tasks SET expires=? WHERE id=?", (time.time() - 1, task))
    assert client.get(f"/api/tasks/{task}").status_code == 404
    # Record requested paths without deleting any test file in this check.
    requested = []
    monkeypatch.setattr(Path, "unlink", lambda path, **kwargs: requested.append(path))
    cookie = client.cookies.get("manxiang_session")
    client.cookies.clear()
    client.post("/api/session")
    assert client.delete(f"/api/tasks/{task}").status_code == 404
    assert requested == []
    client.cookies.clear()
    client.cookies.set("manxiang_session", cookie)
    assert client.delete(f"/api/tasks/{task}").status_code == 204
    assert requested == [
        store.result_path(task),
        store.result_path(task).with_suffix(".partial"),
        store.image_path(image),
    ]
    assert store.image_path(image).is_file()
