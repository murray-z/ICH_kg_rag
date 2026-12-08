"""API 边界与静态站点回退测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from ichkg.api.main import create_app


def test_unknown_api_route_returns_404():
    with TestClient(create_app()) as client:
        response = client.get("/api/does-not-exist")
        assert response.status_code == 404
        assert "text/html" not in response.headers.get("content-type", "")


def test_path_traversal_is_blocked():
    with TestClient(create_app()) as client:
        for path in ("/..%2Fpackage.json", "/%2e%2e%2F%2e%2e%2F.env"):
            response = client.get(path)
            assert response.status_code == 404, path


def test_spa_fallback_still_serves_frontend():
    with TestClient(create_app()) as client:
        response = client.get("/chat")
        assert response.status_code == 200
        assert "text/html" in response.headers.get("content-type", "")
