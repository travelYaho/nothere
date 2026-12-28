"""운영 환경 보안 설정(문서 비공개, CORS, 보안 헤더, 클라이언트 IP)을 검증한다."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from app.core import rate_limit
from app.core.config import Settings, settings
from app.main import app
from app.schemas.user import UserUpdateRequest

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_PUBLISHABLE_KEY="x",
        SUPABASE_SECRET_KEY="x",
        DATABASE_URL="postgresql://u:p@localhost/x",
        **overrides,
    )


@pytest.mark.parametrize(
    ("app_env", "render", "expected"),
    [("", False, False), ("", True, True), ("production", False, True), ("development", True, False)],
)
def test_is_production(app_env, render, expected):
    conf = _settings(APP_ENV=app_env, RENDER=render)
    assert conf.is_production is expected
    assert (conf.cors_origin_regex is None) is expected


def test_production_app_hides_docs_and_sends_hsts():
    script = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "c = TestClient(app)\n"
        "assert [c.get(p).status_code for p in ('/docs', '/redoc', '/openapi.json')] == [404] * 3\n"
        "assert 'Strict-Transport-Security' in c.get('/health').headers\n"
        "r = c.get('/health', headers={'Origin': 'http://192.168.0.2:5173'})\n"
        "assert 'access-control-allow-origin' not in r.headers\n"
        "r = c.get('/health', headers={'Origin': 'https://nothere-3b9c.vercel.app'})\n"
        "assert r.headers['access-control-allow-origin'] == 'https://nothere-3b9c.vercel.app'\n"
    )
    env = {
        **os.environ,
        "APP_ENV": "production",
        "CORS_ORIGINS": "http://localhost:5173,https://nothere-3b9c.vercel.app",
    }
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr


def test_security_headers_on_success_and_error():
    client = TestClient(app)
    for path in ("/health", "/api/users/me"):
        headers = client.get(path).headers
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert headers["Referrer-Policy"] == "no-referrer"


def _request(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": ("10.0.0.1", 1)})


def test_client_ip_trusts_cloudflare_header_only_on_render(monkeypatch):
    request = _request({"CF-Connecting-IP": "203.0.113.7", "X-Forwarded-For": "1.1.1.1"})
    monkeypatch.setattr(settings, "RENDER", False)
    assert rate_limit.client_ip(request) == "10.0.0.1"
    monkeypatch.setattr(settings, "RENDER", True)
    assert rate_limit.client_ip(request) == "203.0.113.7"
    assert rate_limit.client_ip(_request({"X-Forwarded-For": "1.1.1.1"})) == "10.0.0.1"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "https://a/" + "x" * 2048])
def test_profile_image_rejects_unsafe_url(url):
    with pytest.raises(ValidationError):
        UserUpdateRequest(profile_image_url=url)


def test_profile_image_accepts_http_url_and_null():
    assert UserUpdateRequest(profile_image_url="https://k.kakaocdn.net/a.jpg").profile_image_url
    assert UserUpdateRequest(profile_image_url=None).profile_image_url is None
