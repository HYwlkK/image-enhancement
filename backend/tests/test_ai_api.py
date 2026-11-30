import os
import subprocess
import time
from dataclasses import replace

import pytest
from conftest import upload
from fastapi.testclient import TestClient

from app.ai_runtime import ai_ready
from app.main import create_app


def test_restoration_missing_assets_is_unavailable(settings, tmp_path, photo):
    with TestClient(
        create_app(replace(settings, models_dir=tmp_path), start_worker=False)
    ) as client:
        client.post("/api/session")
        image = upload(client, photo)
        assert not client.get("/api/health").json()["capabilities"]["restoration"]
        response = client.post(
            "/api/tasks", json={"image_id": image, "mode": "restore", "style_id": None}
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "PROCESSOR_UNAVAILABLE"


def test_restoration_validates_independent_mode_and_result_dimensions(client, photo):
    image = upload(client, photo)
    for extra in [{"style_id": "comic"}, {"style_id": None, "options": {"brightness": 1.2}}]:
        assert (
            client.post(
                "/api/tasks", json={"image_id": image, "mode": "restore", **extra}
            ).status_code
            == 422
        )
    client.app.state.restoration_ready = True
    task = client.post(
        "/api/tasks", json={"image_id": image, "mode": "restore", "style_id": None}
    ).json()
    store = client.app.state.store
    store.finish(task["task_id"], result_size=(320, 200))
    result = client.get(f"/api/tasks/{task['task_id']}").json()
    assert (result["width"], result["height"]) == (160, 100)
    assert (result["result_width"], result["result_height"]) == (320, 200)


@pytest.mark.skipif(
    os.getenv("MANXIANG_TEST_AI") != "1" or os.name != "nt", reason="可选的 Windows AI 进程树验证"
)
def test_ai_timeout_terminates_owned_process_tree(settings, photo, monkeypatch):
    from app import worker

    if not ai_ready("restoration", settings.models_dir):
        pytest.skip("未安装 AI 引擎")
    calls = []
    original_run = subprocess.run

    def record_run(command, **kwargs):
        result = original_run(command, **kwargs)
        if command[0] == "taskkill":
            calls.append((command, result.returncode))
        return result

    monkeypatch.setattr(worker.subprocess, "run", record_run)
    with TestClient(create_app(replace(settings, ai_run_timeout=0.05))) as client:
        client.post("/api/session")
        image = upload(client, photo)
        response = client.post(
            "/api/tasks", json={"image_id": image, "mode": "restore", "style_id": None}
        )
        assert response.status_code == 202
        task = response.json()
        deadline = time.monotonic() + 20
        while task["status"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.1)
            task = client.get(f"/api/tasks/{task['task_id']}").json()
        assert task["status"] == "failed" and task["error"]["code"] == "PROCESSING_TIMEOUT"
        assert calls and all(code == 0 for _, code in calls)
        assert all(command[-2:] == ["/T", "/F"] for command, _ in calls)
        assert client.app.state.worker.process is None
