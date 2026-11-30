import pytest
from conftest import submit, upload
from fastapi.testclient import TestClient

from app.main import create_app
from app.neural import checked_model_path, model_manifest


def test_all_bundled_models_hashes():
    for model_id in model_manifest():
        assert checked_model_path(model_id).is_file()


def test_model_integrity_corruption_rejected(tmp_path):
    definition = model_manifest()["dct_anime"]
    (tmp_path / definition["filename"]).write_bytes(b"invalid model")
    with pytest.raises(ValueError, match="模型校验失败"):
        checked_model_path("dct_anime", tmp_path)


def test_models_missing_disable_anime_but_not_enhancement(settings, photo, tmp_path):
    from dataclasses import replace

    with TestClient(
        create_app(replace(settings, models_dir=tmp_path), start_worker=False)
    ) as client:
        client.post("/api/session")
        image_id = upload(client, photo)
        assert not client.get("/api/health").json()["processor_ready"]
        assert all(not style["available"] for style in client.get("/api/styles").json()["items"])
        assert client.post("/api/tasks", json={"image_id": image_id}).status_code == 503
        assert submit(client, image_id, mode="enhance", style_id=None)


def test_removed_styles_rejected(client, photo):
    image = upload(client, photo)
    for retired in ("comic", "soft", "pastel", "ghibli", "warm_cel", "warm_cel_hd"):
        response = client.post("/api/tasks", json={"image_id": image, "style_id": retired})
        assert response.status_code == 422
