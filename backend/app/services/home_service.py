"""홈 화면용 요약 데이터를 조립하는 서비스이다."""
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError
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
_cover: tuple[tuple[str | None, str], float, Future] | None = None
_COVER_WAIT = 0.25


def _featured_cover_url(place) -> str | None:
    global _cover
    if place is None:
        return None
    key = (place.tour_content_id, place.name)
    with _lock:
        if _cover is None or _cover[0] != key or monotonic() >= _cover[1]:
            if _cover and not _cover[2].done():
                return None
            snapshot = SimpleNamespace(tour_content_id=key[0], name=key[1])
            future = _executor.submit(photo_gallery.image_for_place, snapshot)
            _cover = (key, monotonic() + 300, future)
        future = _cover[2]
    try:
        return future.result(timeout=_COVER_WAIT)
    except TimeoutError:
        return None
    except Exception:
        with _lock:
            if _cover and _cover[2] is future:
                _cover = None
        return None
