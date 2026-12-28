"""STEP2 조건입력(여행 생성) 및 일정 상세조회 API 의 요청/응답 스키마를 정의한다."""
from datetime import date, datetime, time
from typing import Annotated
from uuid import UUID

from pydantic import Field

from app.schemas.common import APIModel

# 여행 제목 최대 길이. 프론트 입력 제한과 맞춘다.
_TITLE_MAX_LENGTH = 100
# DB 컬럼 크기(VARCHAR(50), BIGINT)를 넘는 값이 500 으로 이어지지 않게 막는다.
_OPTION_MAX_LENGTH = 50
_MAX_REGION_ID = 2**31 - 1
_MAX_EXTRA_MINUTES = 1440
# 개수(2~3개) 검증은 서비스가 하고, 여기서는 비정상적으로 긴 목록만 막는다.
_MAX_TAG_IDS = 20
TagId = Annotated[int, Field(ge=1, le=9999)]


class TripCreateRequest(APIModel):
    """STEP2 폼 제출 요청. preferredExperienceTagIds 의 개수(2~3개) 검증은
    서비스 계층에서 처리해 전용 에러 코드(invalid_preferred_experience_count)를
    반환한다 — pydantic 필드 제약을 걸면 일반 VALIDATION_ERROR(422)로 뭉개진다.
    """
    title: str | None = Field(default=None, max_length=_TITLE_MAX_LENGTH)
    travel_date: date
    region_id: int = Field(ge=1, le=_MAX_REGION_ID)
    companion_type: str | None = Field(default=None, max_length=_OPTION_MAX_LENGTH)
    transport_mode: str | None = Field(default=None, max_length=_OPTION_MAX_LENGTH)
    extra_time_limit_minutes: int | None = Field(default=None, ge=0, le=_MAX_EXTRA_MINUTES)
    preferred_experience_tag_ids: list[TagId] = Field(default_factory=list, max_length=_MAX_TAG_IDS)


class TripCreateResponse(APIModel):
    """POST /trips 201 응답."""
    trip_id: UUID
    title: str
    status: str
    current_step: int
    created_at: datetime


class TripConditionsUpdateRequest(APIModel):
    """PATCH /trips/{tripId}/conditions 부분 수정 요청.

    전부 Optional 이며, 서비스 계층에서 `model_dump(exclude_unset=True)` 로
    실제 요청에 포함된 필드만 골라 반영한다(값을 null 로 지우는 것과 필드
    자체를 안 보낸 것을 구분하기 위해 기본값 None 대신 unset 여부를 본다).
    """
    title: str | None = Field(default=None, max_length=_TITLE_MAX_LENGTH)
    travel_date: date | None = None
    region_id: int | None = Field(default=None, ge=1, le=_MAX_REGION_ID)
    companion_type: str | None = Field(default=None, max_length=_OPTION_MAX_LENGTH)
    transport_mode: str | None = Field(default=None, max_length=_OPTION_MAX_LENGTH)
    extra_time_limit_minutes: int | None = Field(default=None, ge=0, le=_MAX_EXTRA_MINUTES)
    preferred_experience_tag_ids: list[TagId] | None = Field(default=None, max_length=_MAX_TAG_IDS)


class TripConditionsUpdateResponse(APIModel):
    """PATCH /trips/{tripId}/conditions 200 응답."""
    trip_id: UUID
    needs_reanalysis: bool
    warnings: list[str]
    updated_at: datetime


class TripPlaceDetail(APIModel):
    """GET /trips/{tripId} 응답에 포함되는 등록된 장소 한 건.

    STEP3 리스트 카드(Figma node 48:2979/48:3158)엔 이름/방문시간/체류시간만
    보이므로 category 는 포함하지 않는다(TourAPI 소스 장소는 애초에 category 를
    저장하지 않기도 한다 — Place 모델 주석 참고).
    """
    trip_place_id: UUID
    place_id: UUID
    name: str
    visit_order: int
    visit_time: time | None = None
    duration_minutes: int | None = None
    is_fixed: bool


class TripDetailResponse(APIModel):
    """GET /trips/{tripId} 200 응답 — 일정 상세(이어서 진행)."""
    trip_id: UUID
    title: str
    travel_date: date | None
    region_id: int
    region_name: str
    companion_type: str | None
    transport_mode: str | None
    extra_time_limit_minutes: int | None
    status: str
    current_step: int
    needs_reanalysis: bool
    preferred_experience_tag_ids: list[int]
    places: list[TripPlaceDetail]


class TripSummaryResponse(APIModel):
    """GET /trips 목록 카드 한 건 — 보관함 "일정" 탭이 쓴다.

    schemas/home.py 의 ScheduleSummary 와 필드 구성이 같다(id 필드명만 다름) —
    app/services/trip_summary.py 에서 계산 로직을 공유한다.
    """
    trip_id: UUID
    title: str
    travel_date: date | None
    region_name: str
    place_count: int
    status: str
    resume_url: str


class TripListResponse(APIModel):
    """GET /trips 200 응답."""
    trips: list[TripSummaryResponse]
    page: int
    has_next: bool
    total_count: int
