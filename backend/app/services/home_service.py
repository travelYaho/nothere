"""홈 화면용 요약 데이터를 조립하는 서비스이다."""
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock
from time import monotonic
from types import SimpleNamespace

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clients import photo_gallery
from app.core.exceptions import AppError, ErrorCode
from app.repositories.guide_repository import GuideRepository
from app.db.models.trip import IN_PROGRESS_STATUSES
from app.repositories.trip_repository import TripRepository
from app.schemas.home import FeaturedGuideResponse, HomeResponse, HomeUserResponse
from app.schemas.user import CurrentUser
from app.services.trip_summary import build_schedule_summary


# HomeResponse 필드명(schedule_id/draft_schedule/recent_schedules)은 이미 프론트에
# 배포된 홈 화면 계약이라 도메인이 Trip으로 바뀌어도 의도적으로 그대로 유지한다.
class HomeService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.trips = TripRepository(db)
        self.guides = GuideRepository(db)

    def get_home(self, current_user: CurrentUser) -> HomeResponse:
        try:
            draft_schedule = None
            recent_schedules = []
            for trip, count in self.trips.home_trips(current_user.id):
                summary = build_schedule_summary(trip, count)
                if trip.status in IN_PROGRESS_STATUSES:
                    draft_schedule = summary
                else:
                    recent_schedules.append(summary)
            top_guide = self.guides.get_top_public()
        except SQLAlchemyError as exc:
            raise AppError(
                ErrorCode.DB_ERROR,
                "홈 정보를 조회하는 중 오류가 발생했습니다.",
                status_code=500,
            ) from exc

        featured_guide = None
        if top_guide is not None:
            link, trip, region, like_count, place = top_guide
            featured_guide = FeaturedGuideResponse(
                token=link.token,
                title=trip.title,
                region_name=region.name,
                like_count=like_count,
                cover_image_url=_featured_cover_url(place),
            )

        return HomeResponse(
            user=HomeUserResponse(
                id=current_user.id,
                nickname=current_user.nickname,
                profile_image_url=current_user.profile_image_url,
            ),
            draft_schedule=draft_schedule,
            recent_schedules=recent_schedules,
            featured_guide=featured_guide,
        )


# 공개 인기 가이드는 한 건뿐이다. 동시 요청은 같은 작업을 공유하고 DB 객체는 넘기지 않는다.
_executor = ThreadPoolExecutor(max_workers=1)
_lock = Lock()
_CoverKey = tuple[str | None, str]
_cover: tuple[_CoverKey, float, Future[str | None]] | None = None
_inflight: dict[_CoverKey, Future[str | None]] = {}
_COVER_WAIT = 0.25


def _finish_cover(key: _CoverKey, future: Future[str | None]) -> None:
    """요청이 먼저 끝나도 실패한 작업은 캐시에서 제거한다."""
    global _cover
    with _lock:
        if _inflight.get(key) is future:
            del _inflight[key]
        if _cover and _cover[2] is future:
            if future.cancelled() or future.exception() or future.result() is None:
                _cover = None


def _featured_cover_url(place) -> str | None:
    global _cover
    if place is None:
        return None
    key = (place.tour_content_id, place.name)
    submitted = False
    with _lock:
        if _cover and _cover[0] == key and monotonic() < _cover[1]:
            future = _cover[2]
        elif key in _inflight:
            future = _inflight[key]
            _cover = (key, monotonic() + 300, future)
        else:
            # 다른 장소가 실행 중이면 단일 작업자의 큐에서 순서를 기다린다.
            snapshot = SimpleNamespace(tour_content_id=key[0], name=key[1])
            future = _executor.submit(photo_gallery.image_for_place, snapshot)
            _inflight[key] = future
            _cover = (key, monotonic() + 300, future)
            submitted = True
    # 이미 끝난 Future는 등록 즉시 콜백을 실행하므로 잠금 밖에서 등록한다.
    if submitted:
        future.add_done_callback(lambda done: _finish_cover(key, done))
    try:
        url = future.result(timeout=_COVER_WAIT)
    except Exception:
        url = None
    if url is None and future.done():
        # 대기자가 완료 콜백보다 먼저 깨어나도 다음 요청은 바로 재시도할 수 있다.
        _finish_cover(key, future)
    return url
