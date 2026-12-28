"""FastAPI 애플리케이션 진입점이다.

/api 라우터, CORS, health check, 공통 예외 응답을 한곳에서 설정한다.
서버 시작 시 Supabase Postgres 연결 가능 여부도 함께 확인한다.
"""
import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.router import api_router
from app.core.config import settings
from app.core.exceptions import AppError, ErrorCode
from app.core.keep_alive import start_keep_alive
from app.core.logging_setup import suppress_third_party_request_logging
from app.core.perf import PerfLogMiddleware, install_db_listeners
from app.core.rate_limit import limiter
from app.core.security_headers import SecurityHeadersMiddleware
from app.db.session import check_db_connection, get_db

logger = logging.getLogger("yeogimalgo")
logging.basicConfig(level=logging.INFO)
suppress_third_party_request_logging()
install_db_listeners()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """앱 시작 시 DB 연결을 점검하고 종료 시점까지 컨텍스트를 유지한다."""
    try:
        check_db_connection()
        logger.info("Database connection OK")
    except Exception:
        logger.exception("Database connection failed. Check DATABASE_URL.")
    keep_alive = start_keep_alive()
    yield
    if keep_alive is not None:
        keep_alive.cancel()
        with suppress(asyncio.CancelledError):
            await keep_alive


app = FastAPI(
    title="여기말GO API",
    description="여행 일정 수정 서비스 백엔드",
    version="0.1.0",
    lifespan=lifespan,
    # 운영에서는 API 구조를 공개하지 않는다. openapi_url 이 없으면 /docs, /redoc 도 꺼진다.
    openapi_url=None if settings.is_production else "/openapi.json",
)

app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(PerfLogMiddleware)
app.add_middleware(SecurityHeadersMiddleware, hsts=settings.is_production)

app.include_router(api_router, prefix="/api")


# UptimeRobot 같은 모니터링 서비스는 HEAD 로 호출하므로 GET 과 함께 받는다.
@app.head("/health", include_in_schema=False)
@app.get("/health")
def health() -> dict[str, str]:
    """프로세스 생존 여부를 확인하는 최소 health check."""
    return {"status": "ok"}


@app.head("/health/db", include_in_schema=False)
@app.get("/health/db")
def health_db(db: Session = Depends(get_db)) -> JSONResponse:
    """DB 까지 응답하는지 확인한다. 유휴 중단 방지 호출이 쓰므로 실제 테이블을 읽는다."""
    try:
        db.execute(text("SELECT id FROM public.region LIMIT 1")).first()
    except SQLAlchemyError:
        logger.exception("Database health check failed")
        return JSONResponse(status_code=503, content={"status": "error", "database": "unavailable"})
    return JSONResponse(content={"status": "ok", "database": "ok"})


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    """서비스 내부 AppError를 공통 {error:{code,message}} 형식으로 반환한다."""
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(_request: Request, _exc: RateLimitExceeded) -> JSONResponse:
    """요청 횟수 초과를 공통 {error:{code,message}} 형식의 429 로 반환한다."""
    return JSONResponse(
        status_code=429,
        content={"error": {"code": ErrorCode.RATE_LIMITED, "message": "요청이 너무 많아요. 잠시 후 다시 시도해 주세요."}},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Pydantic 검증 오류를 프론트가 쓰기 쉬운 메시지로 변환한다."""
    first = exc.errors()[0] if exc.errors() else {}
    loc_parts = [str(part) for part in first.get("loc", []) if part not in {"body", "query", "path"}]
    field = loc_parts[-1] if loc_parts else None
    message = f"{field} 값이 올바르지 않습니다." if field else "요청 값이 올바르지 않습니다."
    return JSONResponse(
        status_code=422,
        content={"error": {"code": ErrorCode.VALIDATION_ERROR, "message": message}},
    )


@app.exception_handler(SQLAlchemyError)
async def db_error_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
    """예상하지 못한 DB 오류를 공통 에러 형식으로 감싼다."""
    logger.exception("Database error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": ErrorCode.DB_ERROR, "message": "데이터베이스 오류가 발생했습니다."}},
    )
