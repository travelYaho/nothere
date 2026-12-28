"""무료 플랜에서 서버와 DB 가 유휴 상태로 멈추지 않게 자기 공개 주소를 주기적으로 호출한다.

Render 는 외부에서 들어온 HTTP 요청이 15분간 없으면 서버를 재운다. 공개 주소로 보낸 요청은
외부 요청으로 들어오므로 서버가 스스로 깨어 있을 수 있다. /health/db 는 실제 테이블을 읽어
Supabase 의 장기 미사용 일시정지도 함께 막는다.

서버가 이미 내려간 경우는 여기서 해결할 수 없어 .github/workflows/keep-alive.yml 이 깨운다.
"""
import asyncio
import logging

import httpx

from app.core.config import settings

logger = logging.getLogger("yeogimalgo")

_TIMEOUT_SECONDS = 30


async def ping(client: httpx.AsyncClient, url: str) -> bool:
    """한 번 호출한다. 실패해도 예외를 내지 않아 다음 주기가 계속된다."""
    try:
        response = await client.get(url)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("keep-alive ping failed: %s", exc)
        return False
    return True


async def run_keep_alive(url: str, interval_seconds: float) -> None:
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        while True:
            await asyncio.sleep(interval_seconds)
            await ping(client, url)


def start_keep_alive() -> asyncio.Task | None:
    """공개 주소가 있을 때만(=Render 배포) 백그라운드 작업을 시작한다."""
    base_url = settings.RENDER_EXTERNAL_URL.strip().rstrip("/")
    if not settings.KEEP_ALIVE_ENABLED or not base_url:
        return None
    logger.info("keep-alive enabled: every %ss", settings.KEEP_ALIVE_INTERVAL_SECONDS)
    return asyncio.create_task(
        run_keep_alive(f"{base_url}/health/db", settings.KEEP_ALIVE_INTERVAL_SECONDS)
    )
