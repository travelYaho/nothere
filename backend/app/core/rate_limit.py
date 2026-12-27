"""IP 기준 요청 횟수 제한(rate limit)을 정의한다.

전역 기본 한도는 SlowAPIMiddleware 가 모든 라우트에 적용하고, 남용 위험이 큰
엔드포인트(장소 검색)는 데코레이터로 더 낮은 한도를 추가한다.
저장소가 프로세스 메모리라 워커/인스턴스가 여러 개면 한도가 각각 따로 센다.

프록시 뒤에서는 request.client.host 가 프록시 IP 라 모든 사용자가 한 버킷을 공유한다.
Render 는 Cloudflare 를 거쳐 들어오므로 Cloudflare 가 덮어쓰는 CF-Connecting-IP 를 쓴다.
클라이언트가 값을 끼워 넣을 수 있는 X-Forwarded-For 는 쓰지 않는다.
다른 프록시라면 uvicorn 의 `--proxy-headers --forwarded-allow-ips` 를 쓴다(README 참고).
"""
from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings

DEFAULT_LIMIT = "120/minute"
SEARCH_LIMIT = "30/minute"
# 요청 한 번에 외부 API 를 여러 번 부르는 엔드포인트(집중도 분석, 추천, 지오코딩, 공유 가이드).
EXPENSIVE_LIMIT = "30/minute"


def client_ip(request: Request) -> str:
    """요청 횟수를 셀 클라이언트 IP. CF-Connecting-IP 는 Render 에서만 신뢰한다."""
    if settings.RENDER:
        forwarded = request.headers.get("CF-Connecting-IP", "").strip()
        if forwarded:
            return forwarded
    return get_remote_address(request)


limiter = Limiter(
    key_func=client_ip,
    default_limits=[DEFAULT_LIMIT],
    enabled=settings.RATE_LIMIT_ENABLED,
)
