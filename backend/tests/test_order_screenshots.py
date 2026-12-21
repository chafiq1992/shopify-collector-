from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from backend.app import main

BOX = "a" * 32 + ".png"
OLD = "note_20261213_153412_abcdef01.png"
PNG = b"\x89PNG\r\n\x1a\nimage"
PREFIX = "/api/order-screenshots/"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORDER_SCREENSHOT_DIR", str(tmp_path))
    monkeypatch.setattr(main, "_gcs_access_token", AsyncMock(side_effect=AssertionError("unexpected cloud access")))
    main.app.dependency_overrides[main.get_current_user] = lambda: object()
    try:
        yield TestClient(main.app)
    finally:
        main.app.dependency_overrides.pop(main.get_current_user, None)


def test_order_screenshot_requires_collector_login(monkeypatch, tmp_path):
    monkeypatch.setenv("ORDER_SCREENSHOT_DIR", str(tmp_path))
    (tmp_path / BOX).write_bytes(PNG)
    assert TestClient(main.app).get(PREFIX + BOX).status_code == 401


@pytest.mark.parametrize("name", [BOX, OLD])
def test_local_file_is_private_and_does_not_need_cloud(client, name, tmp_path):
    (tmp_path / name).write_bytes(PNG)
    response = client.get(PREFIX + name + "?legacy_bucket=true")
    assert response.status_code == 200 and response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    main._gcs_access_token.assert_not_awaited()


@pytest.mark.parametrize("name", [BOX, "bad.png", "a" * 32 + ".pdf", "note_sample.png", "%2e%2e%2f" + BOX, "bad%5c" + BOX])
def test_unknown_missing_or_traversal_cannot_use_bucket(client, name):
    assert client.get(PREFIX + name + "?legacy_bucket=true").status_code == 404
    main._gcs_access_token.assert_not_awaited()


def test_only_actual_old_bucket_urls_can_fall_back(client, monkeypatch):
    proxy = AsyncMock(return_value=main.Response(PNG))
    monkeypatch.setattr(main, "proxy_image", proxy)
    assert client.get(PREFIX + OLD).status_code == 404
    proxy.assert_not_called()
    assert client.get(PREFIX + OLD + "?legacy_bucket=true").content == PNG
    proxy.assert_awaited_once_with("https://storage.googleapis.com/whatsappinbox/" + OLD)
    proxy.return_value = main.Response(b"<html>error</html>")
    assert client.get(PREFIX + OLD + "?legacy_bucket=true").status_code == 404
