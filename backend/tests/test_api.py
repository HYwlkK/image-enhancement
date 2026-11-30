import asyncio
import io
import json
import os
import struct
import time
import zlib
from dataclasses import replace

import numpy as np
import pytest
from conftest import submit, terminal, upload
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.processing import enhance
from app.schemas import EnhanceOptions, load_styles


def test_session_cookie_and_health(client):
    response = client.post("/api/session")
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert "manxiang_session" not in response.text
    health = client.get("/api/health")
    assert health.status_code == 200 and health.json()["status"] == "ok"
    styles = client.get("/api/styles").json()["items"]
    assert health.json()["processor_ready"] == any(style["available"] for style in styles)
    assert health.headers["cache-control"] == "no-store"
    assert "x-request-id" in health.headers


def test_upload_decode_and_metadata(client, photo):
    response = client.post("/api/images", files={"file": ("../../fake.jpg", photo, "text/plain")})
    assert response.status_code == 201
    data = response.json()
    assert (data["width"], data["height"]) == (160, 100)
    assert "session" not in data and "path" not in data
    assert Image.open(io.BytesIO(client.get(data["preview_url"]).content)).size == (160, 100)


@pytest.mark.parametrize(
    "data,expected",
    [
        (b"", 400),
        (b"not an image", 415),
        (b"\xff\xd8\xffbroken", 400),
        (b"\x89PNG\r\n\x1a\ninvalid", 400),
    ],
)
def test_invalid_uploads(client, data, expected):
    response = client.post("/api/images", files={"file": ("fake.png", data, "image/png")})
    assert response.status_code == expected
    assert response.json()["error"]["request_id"]


def test_byte_limit_before_multipart(client):
    response = client.post(
        "/api/images", content=b"x", headers={"content-length": str(11 * 1024 * 1024)}
    )
    assert response.status_code == 413
    assert not list((client.app.state.store.directory / "images").iterdir())


def test_stream_limit_without_content_length(client):
    chunks = (b"x" * (1024 * 1024) for _ in range(12))
    response = client.post(
        "/api/images", content=chunks, headers={"content-type": "multipart/form-data; boundary=z"}
    )
    assert response.status_code == 413


def test_decoded_pixel_limit(client, photo):
    header = struct.pack(">IIBBBBB", 5000, 4001, 8, 2, 0, 0, 0)
    fake = photo[:16] + header + struct.pack(">I", zlib.crc32(b"IHDR" + header)) + photo[33:]
    response = client.post("/api/images", files={"file": ("huge.png", fake)})
    assert response.status_code == 413


def test_multiple_files_rejected(client, photo):
    response = client.post(
        "/api/images", files=[("file", ("a.png", photo)), ("file", ("b.png", photo))]
    )
    assert response.status_code == 400


def test_transparency_orientation_and_resize(client):
    output = io.BytesIO()
    Image.new("RGBA", (2200, 10), (10, 20, 30, 0)).save(output, "PNG")
    response = client.post("/api/images", files={"file": ("alpha.png", output.getvalue())}).json()
    assert response["transparent"] and response["resized"]
    preview = Image.open(io.BytesIO(client.get(response["preview_url"]).content))
    assert preview.width == 1920 and preview.getpixel((0, 0)) == (255, 255, 255)
    output = io.BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "private metadata"
    Image.new("RGB", (80, 40), "red").save(output, "JPEG", exif=exif)
    response = client.post("/api/images", files={"file": ("rotated.jpg", output.getvalue())}).json()
    decoded = Image.open(io.BytesIO(client.get(response["preview_url"]).content))
    assert decoded.size == (40, 80) and not decoded.getexif()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "bad"},
        {"style_id": "../../weights"},
        {"style_id": None},
        {"mode": "enhance", "style_id": "soft"},
        {"mode": "enhance", "style_id": None, "options": {"brightness": 2}},
        {"mode": "enhance", "style_id": None, "options": {"contrast": 0}},
        {"mode": "enhance", "style_id": None, "options": {"sharpness": -1}},
        {"options": {"file_path": "/private"}},
        {"options": {"brightness": 1.2}},
        {"internal_path": "/etc/passwd"},
    ],
)
def test_invalid_options(client, photo, kwargs):
    identifier = upload(client, photo)
    response = client.post("/api/tasks", json={"image_id": identifier, **kwargs})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_OPTIONS"
    assert client.get("/api/tasks").json()["items"] == []


def test_cross_session_all_endpoints(client, settings, photo):
    image = upload(client, photo)
    task = submit(client, image)
    with TestClient(
        create_app(
            replace(settings, data_dir=settings.data_dir.parent / "other"), start_worker=False
        )
    ) as other:
        other.post("/api/session")
        stranger_cookie = other.cookies["manxiang_session"]
    old_cookie = client.cookies["manxiang_session"]
    client.cookies.set("manxiang_session", stranger_cookie, domain="testserver.local", path="/")
    for path in [
        f"/api/images/{image}",
        f"/api/tasks/{task}",
        f"/api/tasks/{task}/result",
        f"/api/tasks/{task}/download",
    ]:
        assert client.get(path).status_code == 404
    assert client.delete(f"/api/tasks/{task}").status_code == 404
    assert client.post("/api/tasks", json={"image_id": image}).status_code == 404
    client.cookies.set("manxiang_session", old_cookie, domain="testserver.local", path="/")
    assert client.get(f"/api/tasks/{task}").status_code == 200


def test_origin_csrf_and_no_credentials(client, photo):
    assert (
        client.post("/api/session", headers={"origin": "https://evil.example"}).status_code == 403
    )
    assert client.post("/api/session", headers={"origin": "null"}).status_code == 403
    assert client.post("/api/session", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.post("/api/session", headers={"origin": "http://testserver"}).status_code == 200
    client.cookies.clear()
    assert client.post("/api/images", files={"file": ("a.png", photo)}).status_code == 404


def test_queue_limit_busy_and_retry(client, photo):
    image = upload(client, photo)
    task = submit(client, image)
    for _ in range(4):
        assert submit(client, image) != task
    overflow = client.post(
        "/api/tasks", json={"image_id": image, "mode": "enhance", "style_id": None}
    )
    assert overflow.status_code == 429
    assert client.delete(f"/api/tasks/{task}").status_code == 409
    assert client.get(f"/api/tasks/{task}/download").status_code == 409
    assert client.get(f"/api/tasks/{task}/result").status_code == 409


def test_history_limit_and_clear_preserves_files(client, photo):
    image = upload(client, photo)
    ids = []
    for _ in range(11):
        task = submit(client, image)
        client.app.state.store.finish(task, "TEST_FAILURE", "Controlled failure")
        ids.append(task)
    listed = client.get("/api/tasks").json()["items"]
    assert len(listed) == 10 and listed[0]["task_id"] == ids[-1]
    assert ids[0] not in {t["task_id"] for t in listed}
    assert client.delete("/api/history").status_code == 204
    assert client.get("/api/tasks").json()["items"] == []
    assert client.get(f"/api/images/{image}").status_code == 200
    assert client.get(f"/api/tasks/{ids[0]}").status_code == 200
    task = submit(client, image)
    assert len(client.get("/api/tasks").json()["items"]) == 1
    assert client.get("/api/tasks").json()["items"][0]["task_id"] == task


@pytest.mark.skipif(os.getenv("MANXIANG_KEEP_TEST_FILES") == "1", reason="本次不执行文件删除")
def test_expiry_cleanup_and_running_pin(client, photo):
    store = client.app.state.store
    store.auto_cleanup = True
    image = upload(client, photo)
    task = submit(client, image)
    store.execute("UPDATE images SET expires=? WHERE id=?", (time.time() - 1, image))
    store.cleanup()
    assert client.get(f"/api/images/{image}").status_code == 200
    store.finish(task, "FAIL", "Failure")
    store.execute("UPDATE tasks SET expires=? WHERE id=?", (time.time() - 1, task))
    store.execute("UPDATE images SET expires=? WHERE id=?", (time.time() - 1, image))
    assert client.get(f"/api/tasks/{task}/download").status_code == 404
    assert client.get("/api/tasks").json()["items"][0]["expired"]
    store.cleanup()
    assert client.get(f"/api/images/{image}").status_code == 404
    assert client.get(f"/api/tasks/{task}").status_code == 404


@pytest.mark.skipif(os.getenv("MANXIANG_KEEP_TEST_FILES") == "1", reason="本次不执行文件删除")
def test_delete_shared_images_and_missing_file(client, photo):
    store = client.app.state.store
    image = upload(client, photo)
    first = submit(client, image)
    second = submit(client, image)
    store.finish(first, "FAIL", "Failure")
    store.finish(second, "FAIL", "Failure")
    assert client.delete(f"/api/tasks/{first}").status_code == 204
    assert client.get(f"/api/images/{image}").status_code == 200
    assert client.delete(f"/api/tasks/{second}").status_code == 204
    assert client.get(f"/api/images/{image}").status_code == 404
    image = upload(client, photo)
    store.image_path(image).unlink()
    assert client.get(f"/api/images/{image}").status_code == 404


def test_restart_marks_old_tasks_failed(settings, photo):
    with TestClient(create_app(settings, start_worker=False)) as first:
        first.post("/api/session")
        image = upload(first, photo)
        task = submit(first, image)
        cookie = first.cookies["manxiang_session"]
    with TestClient(create_app(settings, start_worker=False)) as second:
        second.cookies.set("manxiang_session", cookie)
        row = second.get(f"/api/tasks/{task}").json()
        assert row["status"] == "failed" and row["error"]["code"] == "SERVICE_RESTARTED"
        assert submit(second, image) != task


def test_missing_config_enhance_still_available(settings, photo):
    with TestClient(
        create_app(
            replace(settings, styles_file=settings.data_dir / "missing.json"), start_worker=False
        )
    ) as client:
        client.post("/api/session")
        image = upload(client, photo)
        assert not client.get("/api/health").json()["processor_ready"]
        assert client.post("/api/tasks", json={"image_id": image}).status_code == 503
        assert submit(client, image, mode="enhance", style_id=None)


@pytest.mark.parametrize("mode,style", [("enhance", None)])
def test_real_worker_full_flow(settings, photo, mode, style):
    with TestClient(create_app(settings)) as client:
        client.post("/api/session")
        image = upload(client, photo)
        task = submit(client, image, mode=mode, style_id=style)
        finished, states = terminal(client, task)
        assert finished["status"] == "succeeded", finished
        assert set(states) <= {"queued", "running", "succeeded"}
        response = client.get(finished["download_url"])
        assert response.status_code == 200 and task in response.headers["content-disposition"]
        output = Image.open(io.BytesIO(response.content))
        assert output.format == "PNG" and output.size == (160, 100) and not output.getexif()
        original = np.array(Image.open(io.BytesIO(photo)))
        if mode == "enhance":
            np.testing.assert_array_equal(np.array(output), original)
        else:
            assert np.mean(np.abs(np.array(output).astype(float) - original)) > 1
        if os.getenv("MANXIANG_KEEP_TEST_FILES") != "1":
            assert client.delete(f"/api/tasks/{task}").status_code == 204
            assert client.get(finished["download_url"]).status_code == 404


def test_real_worker_timeout_and_queue_expiry(settings, photo):
    with TestClient(create_app(replace(settings, run_timeout=0.01))) as client:
        client.post("/api/session")
        image = upload(client, photo)
        task = submit(client, image)
        finished, _ = terminal(client, task)
        assert finished["status"] == "failed"
        assert finished["error"]["code"] == "PROCESSING_TIMEOUT"
        assert finished["download_url"] is None
        assert not client.app.state.store.result_path(task).exists()


def test_real_worker_failure_and_recovery(settings, photo):
    with TestClient(create_app(settings)) as client:
        client.post("/api/session")
        image = upload(client, photo)
        client.app.state.store.image_path(image).write_bytes(b"corrupt")
        task = submit(client, image)
        finished, _ = terminal(client, task)
        assert finished["status"] == "failed" and finished["error"]["code"] == "PROCESSING_FAILED"
        assert client.get(f"/api/tasks/{task}/download").status_code == 404
        fresh = upload(client, photo)
        retry = submit(client, fresh)
        assert terminal(client, retry)[0]["status"] == "succeeded"


def test_neutral_and_brightness_enhancement(photo):
    image = Image.open(io.BytesIO(photo)).convert("RGB")
    options = EnhanceOptions().model_dump()
    np.testing.assert_array_equal(np.array(enhance(image, options)), np.array(image))
    options["brightness"] = 1.4
    brighter = enhance(image, options)
    assert np.mean(brighter) > np.mean(image)


def test_single_anime_preset_and_path_validation(settings, tmp_path):
    styles = load_styles(settings.styles_file)
    assert list(styles) == ["anime_hd"]
    assert styles["anime_hd"].preset_version == "5.0.0"
    invalid = json.loads(settings.styles_file.read_text("utf-8"))
    invalid[0]["parameters"]["file_path"] = "bad"
    config = tmp_path / "bad.json"
    config.write_text(json.dumps(invalid), "utf-8")
    with pytest.raises(ValueError):
        load_styles(config)


def test_no_path_traversal_and_errors(client):
    assert client.get("/api/images/not-a-uuid").status_code == 404
    assert client.get("/api/tasks/..%2F..%2Fprivate").status_code == 404
    assert client.get("/api/unknown").status_code == 404
    assert "data_dir" not in client.get("/api/health").text


def test_queue_timeout_is_separate_from_run_timeout(client, photo):
    image = upload(client, photo)
    task = submit(client, image)
    store = client.app.state.store
    store.execute(
        "UPDATE tasks SET created=? WHERE id=?",
        (time.time() - client.app.state.worker.settings.queue_timeout - 1, task),
    )

    async def tick():
        background = asyncio.create_task(client.app.state.worker.run())
        await asyncio.sleep(0.1)
        background.cancel()
        try:
            await background
        except asyncio.CancelledError:
            pass

    client.portal.call(tick)
    finished = client.get(f"/api/tasks/{task}").json()
    assert finished["status"] == "failed"
    assert finished["error"]["code"] == "QUEUE_TIMEOUT"
    assert finished["started_at"] is None


def test_single_instance_lock(client, settings):
    with pytest.raises(RuntimeError, match="数据目录正在使用"):
        with TestClient(create_app(settings, start_worker=False)):
            pass
    assert client.get("/api/health").status_code == 200


def test_interactive_docs_csp(client):
    response = client.get("/docs")
    assert response.status_code == 200
    assert "cdn.jsdelivr.net" in response.headers["content-security-policy"]
    assert "cdn.jsdelivr.net" not in client.get("/api/health").headers["content-security-policy"]
