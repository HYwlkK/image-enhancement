import io
import os
import shutil
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.config import Settings
from app.main import create_app


@pytest.fixture
def tmp_path():
    # Use a dedicated temp folder with inherited Windows ACLs.
    path = Path(tempfile.gettempdir()) / ("manxiang-case-" + str(uuid4()))
    path.mkdir()
    try:
        yield path
    finally:
        if os.getenv("MANXIANG_KEEP_TEST_FILES") != "1":
            shutil.rmtree(path)


@pytest.fixture
def photo():
    image = Image.new("RGB", (160, 100), "#a4cce1")
    draw = ImageDraw.Draw(image)
    draw.ellipse((15, 10, 45, 40), fill="#edbd68")
    draw.polygon(
        [(0, 90), (45, 35), (80, 75), (115, 20), (160, 80), (160, 100), (0, 100)], fill="#4f946e"
    )
    draw.rectangle((65, 65, 95, 95), fill="#de7354")
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "runtime")


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, start_worker=False)) as client:
        client.post("/api/session")
        yield client


def upload(client, photo):
    response = client.post("/api/images", files={"file": ("photo.png", photo, "image/png")})
    assert response.status_code == 201, response.text
    return response.json()["image_id"]


def submit(client, identifier, **kwargs):
    response = client.post(
        "/api/tasks", json={"image_id": identifier, "mode": "enhance", "style_id": None, **kwargs}
    )
    assert response.status_code == 202, response.text
    return response.json()["task_id"]


def terminal(client, identifier, timeout=20):
    end = time.monotonic() + timeout
    states = []
    while time.monotonic() < end:
        response = client.get(f"/api/tasks/{identifier}")
        assert response.status_code == 200
        task = response.json()
        states.append(task["status"])
        if task["status"] in {"succeeded", "failed"}:
            return task, states
        time.sleep(0.04)
    raise AssertionError("Task did not finish")
