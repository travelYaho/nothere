"""유휴 중단 방지 작업과 DB 헬스체크를 검증한다."""
import asyncio
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core import keep_alive
from app.core.config import settings
from app.db.session import get_db
from app.main import app


@pytest.fixture
def db():
    session = MagicMock()
    app.dependency_overrides[get_db] = lambda: session
    yield session
    app.dependency_overrides.clear()


def test_health_db_ok(db):
    res = TestClient(app).get("/health/db")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "database": "ok"}


def test_health_endpoints_accept_head_and_still_read_db(db):
    client = TestClient(app)
    assert client.head("/health").status_code == 200
    db.execute.assert_not_called()
    assert client.head("/health/db").status_code == 200
    db.execute.assert_called_once()


def test_health_db_returns_503_without_leaking_details(db):
    db.execute.side_effect = OperationalError("SELECT", {}, Exception("secret-host refused"))
    res = TestClient(app).get("/health/db")
    assert res.status_code == 503
    assert "secret-host" not in res.text


@pytest.mark.parametrize(("enabled", "url"), [(False, "https://api.example.com"), (True, "")])
def test_does_not_start_when_disabled_or_local(monkeypatch, enabled, url):
    monkeypatch.setattr(settings, "KEEP_ALIVE_ENABLED", enabled)
    monkeypatch.setattr(settings, "RENDER_EXTERNAL_URL", url)
    assert keep_alive.start_keep_alive() is None


def test_keeps_pinging_after_failures(monkeypatch):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(503 if len(calls) == 2 else 200)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        keep_alive.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(settings, "KEEP_ALIVE_ENABLED", True)
    monkeypatch.setattr(settings, "RENDER_EXTERNAL_URL", "https://api.example.com/")
    monkeypatch.setattr(settings, "KEEP_ALIVE_INTERVAL_SECONDS", 0)

    async def scenario():
        task = keep_alive.start_keep_alive()
        async with asyncio.timeout(5):
            while len(calls) < 3:
                await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert set(calls) == {"https://api.example.com/health/db"}
