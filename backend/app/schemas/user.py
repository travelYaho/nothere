"""사용자 조회/수정 API 와 인증 의존성에서 쓰는 스키마를 정의한다."""
from uuid import UUID

from pydantic import Field, field_validator

from app.schemas.common import APIModel


class UserResponse(APIModel):
    """프론트에 반환하는 기본 사용자 프로필 응답."""
    id: UUID
    email: str
    nickname: str
    profile_image_url: str | None = None


class UserUpdateRequest(APIModel):
    """부분 수정 가능한 사용자 입력값."""
    nickname: str | None = Field(default=None, min_length=1, max_length=50)
    profile_image_url: str | None = Field(default=None, max_length=2048)

    @field_validator("profile_image_url")
    @classmethod
    def http_url_only(cls, value: str | None) -> str | None:
        """javascript:, data: 같은 스킴이 프로필 이미지로 저장되지 않게 막는다."""
        if value and not value.lower().startswith(("https://", "http://")):
            raise ValueError("http(s) URL 만 사용할 수 있습니다.")
        return value


class CurrentUser(APIModel):
    """JWT 검증 후 내부 로직에서 재사용하는 현재 사용자 정보."""
    id: UUID
    email: str
    nickname: str
    profile_image_url: str | None = None


class UserStatsResponse(APIModel):
    """마이페이지 통계 카드 응답 — 일정 생성 시작 수 / 확정까지 간 수."""
    total_trip_count: int
    confirmed_trip_count: int
