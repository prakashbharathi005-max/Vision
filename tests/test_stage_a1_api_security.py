"""Stage A.1 tests: Complete API Security Hardening, Token Auth, CSRF, and Dashboard Token Support."""

from types import SimpleNamespace

from fastapi import HTTPException
import pytest
from starlette.requests import Request

from app.config import get_settings
from app.main import app
from app.security.auth import require_authorized_operator


def _make_request(
    *,
    method: str = "GET",
    client_host: str = "127.0.0.1",
    headers: dict[str, str] | None = None,
) -> Request:
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "method": method,
        "path": "/api/v1/tasks",
        "headers": raw_headers,
        "client": (client_host, 12345),
        "server": ("127.0.0.1", 8000),
        "scheme": "http",
    }
    return Request(scope)


def test_only_health_is_public_and_all_sensitive_routes_require_token(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setenv("VISION_API_TOKEN", "stage-a1-secret-token")
    get_settings.cache_clear()
    try:
        # Public health endpoint remains accessible without token
        health = test_client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        protected_gets = [
            "/api/v1/profile",
            "/api/v1/candidate-profile",
            "/api/v1/tasks",
            "/api/v1/reminders",
            "/api/v1/notifications",
            "/api/v1/memory",
            "/api/v1/conversations",
            "/api/v1/audit-logs",
            "/api/v1/jobs",
            "/api/v1/job-sources",
            "/api/v1/job-discovery/status",
            "/api/v1/sources",
            "/api/v1/approvals",
            "/api/v1/resumes",
            "/api/v1/applications",
            "/api/v1/settings",
        ]
        for path in protected_gets:
            assert test_client.get(path).status_code == 401, f"Expected 401 on {path}"
            assert (
                test_client.get(path, headers={"X-Vision-Token": "wrong-token"}).status_code == 403
            ), f"Expected 403 on {path}"
            ok = test_client.get(path, headers={"X-Vision-Token": "stage-a1-secret-token"})
            assert ok.status_code == 200, f"Expected 200 on {path}"

        # Protected POST endpoints
        assert test_client.post("/api/v1/assistant/chat", json={"message": "hello"}).status_code == 401
        chat_ok = test_client.post(
            "/api/v1/assistant/chat",
            json={"message": "hello"},
            headers={"Authorization": "Bearer stage-a1-secret-token"},
        )
        assert chat_ok.status_code == 200

        # /api/v1/settings never leaks VISION_API_TOKEN
        settings_json = test_client.get(
            "/api/v1/settings",
            headers={"X-Vision-Token": "stage-a1-secret-token"},
        ).json()
        assert "stage-a1-secret-token" not in str(settings_json)
        assert "vision_api_token" not in settings_json
    finally:
        monkeypatch.delenv("VISION_API_TOKEN", raising=False)
        get_settings.cache_clear()


def test_cross_origin_and_non_loopback_safeguards(client, monkeypatch):
    test_client, _ = client

    # Cross-origin mutating requests blocked even in local mode
    assert (
        test_client.post(
            "/api/v1/tasks",
            json={"title": "Injected task"},
            headers={"Origin": "https://evil.example"},
        ).status_code
        == 403
    )
    assert (
        test_client.put(
            "/api/v1/profile",
            json={"full_name": "Attacker"},
            headers={"Referer": "https://evil.example/attack"},
        ).status_code
        == 403
    )

    # Loopback vs non-loopback without VISION_API_TOKEN
    monkeypatch.delenv("VISION_API_TOKEN", raising=False)
    get_settings.cache_clear()

    assert require_authorized_operator(_make_request(client_host="127.0.0.1")) == "owner"
    with pytest.raises(HTTPException) as exc:
        require_authorized_operator(_make_request(client_host="203.0.113.10"))
    assert exc.value.status_code == 403


def test_dashboard_session_token_ui_and_router_coverage(client):
    test_client, _ = client
    html = test_client.get("/").text
    js = test_client.get("/static/js/dashboard.js").text

    assert "operatorTokenInput" in html
    assert "saveOperatorToken" in html
    assert "clearOperatorToken" in html
    assert "sessionStorage" in js
    assert "localStorage" not in js
    assert "X-Vision-Token" in js

    # Every /api/v1/* route except /api/v1/health has dependencies attached.
    # Newer FastAPI versions expose included routers as nested route objects.
    http_routes = []
    for route in app.routes:
        if hasattr(route, "methods") and route.path.startswith("/api/v1"):
            http_routes.append(route)
        elif hasattr(route, "original_router"):
            http_routes.extend(
                child
                for child in route.original_router.routes
                if hasattr(child, "methods") and child.path.startswith("/api/v1")
            )
    public_paths = sorted({r.path for r in http_routes if not getattr(r, "dependencies", None)})
    assert public_paths == ["/api/v1/health"]
