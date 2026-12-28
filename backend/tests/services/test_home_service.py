"""HomeService 가 Schedule -> Trip 전환 후에도 기존 응답 계약을 지키는지 검증한다.

실제 DB 없이, TripRepository 를 가짜 객체로 바꿔서 순수 조합 로직만 확인한다.
"""
from datetime import date
from unittest.mock import MagicMock
from uuid import uuid4

from app.schemas.user import CurrentUser
from app.services.home_service import HomeService


def _fake_trip(**overrides):
    trip = MagicMock()
    trip.id = overrides.get("id", uuid4())
    trip.title = overrides.get("title", "제주도 여행")
    trip.travel_date = overrides.get("travel_date", date(2026, 9, 12))
    trip.status = overrides.get("status", "draft")
    trip.region.name = overrides.get("region_name", "제주")
    return trip


def test_get_home_maps_trip_fields_into_legacy_schedule_summary_shape():
    """Trip 객체를 ScheduleSummary(schedule_id/title/travel_date/status) 로 정확히 옮기는지 확인.

    HomeResponse 의 draft_schedule/recent_schedules 필드명은 이미 배포된 홈 화면
    계약이라 Trip 전환 이후에도 그대로 유지되어야 한다.
    """
    service = HomeService(db=MagicMock())
    draft = _fake_trip(status="draft")
    recent = [_fake_trip(status="completed"), _fake_trip(status="completed")]

    service.trips = MagicMock()
    service.trips.home_trips.return_value = [(t, 4) for t in [draft, *recent]]
    service.guides = MagicMock()
    service.guides.get_top_public.return_value = None

    current_user = CurrentUser(id=uuid4(), email="tester@example.com", nickname="테스터")
    response = service.get_home(current_user)

    assert response.draft_schedule is not None
    assert response.draft_schedule.schedule_id == draft.id
    assert response.draft_schedule.title == draft.title
    assert response.draft_schedule.travel_date == draft.travel_date
    assert response.draft_schedule.status == "draft"
    assert response.draft_schedule.region_name == "제주"
    assert response.draft_schedule.place_count == 4
    assert response.draft_schedule.resume_url == f"/trips/{draft.id}/places"

    assert len(response.recent_schedules) == 2
    assert response.recent_schedules[0].schedule_id == recent[0].id
    assert response.recent_schedules[0].resume_url == f"/trips/{recent[0].id}/saved"

    service.trips.home_trips.assert_called_once_with(current_user.id)


def test_get_home_without_draft_trip_returns_none_and_excludes_nothing():
    service = HomeService(db=MagicMock())
    service.trips = MagicMock()
    service.trips.home_trips.return_value = []
    service.guides = MagicMock()
    service.guides.get_top_public.return_value = None

    current_user = CurrentUser(id=uuid4(), email="tester@example.com", nickname="테스터")
    response = service.get_home(current_user)

    assert response.draft_schedule is None
    assert response.recent_schedules == []
    service.trips.home_trips.assert_called_once_with(current_user.id)


def test_get_home_includes_top_liked_public_guide_as_featured_guide():
    service = HomeService(db=MagicMock())
    service.trips = MagicMock()
    service.trips.home_trips.return_value = []
    link = MagicMock(token="tok123")
    trip = _fake_trip(title="대전 여행")
    region = MagicMock()
    region.name = "대전"
    service.guides = MagicMock()
    service.guides.get_top_public.return_value = (link, trip, region, 7, None)

    response = service.get_home(CurrentUser(id=uuid4(), email="t@example.com", nickname="t"))

    assert response.featured_guide is not None
    assert response.featured_guide.token == "tok123"
    assert response.featured_guide.title == "대전 여행"
    assert response.featured_guide.region_name == "대전"
    assert response.featured_guide.like_count == 7
    assert response.featured_guide.cover_image_url is None


def test_get_home_featured_guide_uses_first_place_image(monkeypatch):
    service = HomeService(db=MagicMock())
    service.trips = MagicMock()
    service.trips.home_trips.return_value = []
    place = MagicMock()
    place.tour_content_id = "123"
    place.name = "한옥마을"
    link = MagicMock(token="tok123")
    trip = _fake_trip(title="대전 여행")
    region = MagicMock()
    region.name = "대전"
    service.guides = MagicMock()
    service.guides.get_top_public.return_value = (link, trip, region, 7, place)
    monkeypatch.setattr(
        "app.services.home_service.photo_gallery.image_for_place",
        lambda _place: "https://img.example/place.jpg",
    )

    response = service.get_home(CurrentUser(id=uuid4(), email="t@example.com", nickname="t"))

    assert response.featured_guide is not None
    assert response.featured_guide.cover_image_url == "https://img.example/place.jpg"
    service.guides.cover_image_url.assert_not_called()


def test_get_home_featured_guide_is_none_without_public_guides():
    service = HomeService(db=MagicMock())
    service.trips = MagicMock()
    service.trips.home_trips.return_value = []
    service.guides = MagicMock()
    service.guides.get_top_public.return_value = None

    response = service.get_home(CurrentUser(id=uuid4(), email="t@example.com", nickname="t"))

    assert response.featured_guide is None


def test_slow_cover_reuses_background_result(monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from app.services import home_service as home

    release = Event()
    lookup = MagicMock(side_effect=lambda _: release.wait(2) and "https://example.org/a.jpg")
    monkeypatch.setattr(home.photo_gallery, "image_for_place", lookup)
    monkeypatch.setattr(home, "_cover", None)
    monkeypatch.setattr(home, "_COVER_WAIT", 0)
    place = SimpleNamespace(tour_content_id="42", name="A")
    try:
        assert home._featured_cover_url(place) is None
        assert home._featured_cover_url(place) is None
    finally:
        release.set()
    monkeypatch.setattr(home, "_COVER_WAIT", 1)
    assert home._featured_cover_url(place) == "https://example.org/a.jpg"
    lookup.assert_called_once()


def test_cover_failure_does_not_block_retry(monkeypatch):
    from types import SimpleNamespace

    from app.services import home_service as home

    lookup = MagicMock(side_effect=[RuntimeError(), "https://example.org/b.jpg"])
    monkeypatch.setattr(home.photo_gallery, "image_for_place", lookup)
    monkeypatch.setattr(home, "_cover", None)
    place = SimpleNamespace(tour_content_id=None, name="B")
    assert home._featured_cover_url(place) is None
    assert home._featured_cover_url(place) == "https://example.org/b.jpg"


def test_none_cover_is_retried_and_success_is_cached(monkeypatch):
    from types import SimpleNamespace
    from app.services import home_service as home

    lookup = MagicMock(side_effect=[None, "https://example.org/recovered.jpg"])
    monkeypatch.setattr(home.photo_gallery, "image_for_place", lookup)
    monkeypatch.setattr(home, "_cover", None)
    place = SimpleNamespace(tour_content_id="1", name="A")
    assert home._featured_cover_url(place) is None
    assert home._cover is None
    assert home._featured_cover_url(place) == "https://example.org/recovered.jpg"
    assert home._featured_cover_url(place) == "https://example.org/recovered.jpg"
    assert lookup.call_count == 2


def test_changed_place_queues_once_and_old_failure_preserves_new_cover(monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    from app.services import home_service as home

    started, release, next_started = Event(), Event(), Event()
    calls = []

    def lookup(place):
        calls.append(place.name)
        if place.name == "A":
            started.set()
            release.wait(3)
            return None
        next_started.set()
        return "https://example.org/b.jpg"

    monkeypatch.setattr(home.photo_gallery, "image_for_place", lookup)
    monkeypatch.setattr(home, "_cover", None)
    monkeypatch.setattr(home, "_COVER_WAIT", 0)
    a = SimpleNamespace(tour_content_id="1", name="A")
    b = SimpleNamespace(tour_content_id="2", name="B")
    try:
        assert home._featured_cover_url(a) is None
        assert started.wait(1)
        assert home._featured_cover_url(b) is None
        assert home._featured_cover_url(b) is None
        assert not next_started.is_set()
    finally:
        release.set()
    assert next_started.wait(1)
    monkeypatch.setattr(home, "_COVER_WAIT", 1)
    assert home._featured_cover_url(b) == "https://example.org/b.jpg"
    assert calls == ["A", "B"]
