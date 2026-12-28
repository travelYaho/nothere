"""RecommendationService.create_request(STEP6) 동작 검증."""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import AppError, ErrorCode
from app.domains.recommendation import candidates as candidate_pipeline
from app.domains.recommendation.scoring import compute_route_score
from app.domains.recommendation.service import RecommendationService
from app.schemas.user import CurrentUser


def _user() -> CurrentUser:
    return CurrentUser(id=uuid4(), email="t@example.com", nickname="테스터", profile_image_url=None)


def _setup_common(svc: RecommendationService, user: CurrentUser, monkeypatch):
    trip_place_id = uuid4()
    trip_id = uuid4()
    place_id = uuid4()

    tp = SimpleNamespace(id=trip_place_id, trip_id=trip_id, place_id=place_id)
    trip = SimpleNamespace(id=trip_id, user_id=user.id, travel_date=None)

    svc.repo.get_trip_place = MagicMock(return_value=tp)
    svc.repo.get_trip_owned = MagicMock(return_value=trip)
    svc.repo.get_experience_tag_code_map = MagicMock(return_value={"history_culture": 1})
    svc.repo.list_trip_place_ids = MagicMock(return_value={place_id})
    svc.repo.get_places_map = MagicMock(return_value={place_id: SimpleNamespace(name="원래장소")})
    svc.repo.list_nearby_recommendable_places = MagicMock(return_value=[])

    monkeypatch.setattr(
        "app.domains.recommendation.service.get_place_coords",
        lambda db, place_id: (37.5, 127.0),
    )
    return trip_place_id


def test_create_request_rejects_invalid_search_mode():
    db = MagicMock()
    svc = RecommendationService(db)
    user = _user()
    svc.repo.get_trip_place = MagicMock(return_value=SimpleNamespace(id=uuid4(), trip_id=uuid4(), place_id=uuid4()))
    svc.repo.get_trip_owned = MagicMock(return_value=SimpleNamespace(id=uuid4(), user_id=user.id))

    with pytest.raises(AppError) as exc:
        svc.create_request(uuid4(), user, purpose_tag_ids=None, search_mode="not_a_mode")

    assert exc.value.code == ErrorCode.INVALID_SEARCH_MODE


def test_create_request_raises_when_origin_has_no_coords(monkeypatch):
    db = MagicMock()
    svc = RecommendationService(db)
    user = _user()
    svc.repo.get_trip_place = MagicMock(return_value=SimpleNamespace(id=uuid4(), trip_id=uuid4(), place_id=uuid4()))
    svc.repo.get_trip_owned = MagicMock(return_value=SimpleNamespace(id=uuid4(), user_id=user.id))
    monkeypatch.setattr(
        "app.domains.recommendation.service.get_place_coords", lambda db, place_id: None
    )

    with pytest.raises(AppError) as exc:
        svc.create_request(uuid4(), user, purpose_tag_ids=None, search_mode=None)

    assert exc.value.status_code == 422


def test_create_request_creates_candidates_from_tour_api(monkeypatch):
    db = MagicMock()
    svc = RecommendationService(db)
    user = _user()
    trip_place_id = _setup_common(svc, user, monkeypatch)

    tour_item = SimpleNamespace(
        content_id="tour-1",
        name="창덕궁",
        latitude=37.58,
        longitude=127.0,
        area_cd="11",
        signgu_cd="11110",
        category_code="A0201",
        address="서울 종로구 율곡로 99",
    )
    monkeypatch.setattr(candidate_pipeline, "fetch_nearby_places", lambda *a, **k: [tour_item])
    monkeypatch.setattr(
        candidate_pipeline, "get_spots_and_items_for_codes", lambda *a, **k: ([], {}, False)
    )

    created_place = SimpleNamespace(id=uuid4())
    svc.places.get_or_create = MagicMock(return_value=created_place)
    svc.repo.upsert_place_experience_tags = MagicMock()

    saved_request = SimpleNamespace(id=uuid4())
    svc.repo.create_request_with_candidates = MagicMock(return_value=saved_request)

    result = svc.create_request(
        trip_place_id, user, purpose_tag_ids=[1], search_mode="default"
    )

    assert result["status"] == "success"
    assert result["candidateCount"] == 1
    svc.places.get_or_create.assert_called_once_with(
        source_type="tour_api",
        tour_content_id="tour-1",
        name="창덕궁",
        longitude=127.0,
        latitude=37.58,
        address="서울 종로구 율곡로 99",
        area_cd="11",
        signgu_cd="11110",
    )
    svc.repo.create_request_with_candidates.assert_called_once()
    args, _ = svc.repo.create_request_with_candidates.call_args
    row_dicts = args[3]
    assert row_dicts[0]["candidate_place_id"] == created_place.id
    assert row_dicts[0]["feasibility_status"] == "UNKNOWN"
    assert isinstance(row_dicts[0]["experience_score"], Decimal)


# —— 허용시간 안에 갈 수 있는 후보 중에서 상위 5곳을 고르는지(수정 1) ——
#
# 외부 API는 전부 가짜로 바꾸고, 도보 구간은 실제 RouteService(직선거리 추정)로 계산한다 —
# create_request(미리 거르기)와 score_routes(기존 한도 판정)가 같은 계산을 쓰는지 같이 본다.
# 좌표: 원래 장소 O(37.5, 127.0), 앞 장소 P(서쪽 0.001°), 뒤 장소 N(동쪽 0.001°).
# 북쪽으로 0.0020° → 추가 5분, 0.0060° → 추가 20분, 0.0225° → 추가 84분(도보 기준 실측).
_ORIGIN = (37.5, 127.0)
_PREV = (37.5, 126.999)
_NEXT = (37.5, 127.001)


def _tour_item(content_id: str, name: str, dlat: float, category_code: str | None):
    return SimpleNamespace(
        content_id=content_id,
        name=name,
        latitude=_ORIGIN[0] + dlat,
        longitude=_ORIGIN[1],
        area_cd="11",
        signgu_cd="11110",
        category_code=category_code,
        address=None,
    )


def _far_high_experience_items():
    """A~E: 역사관광지(A0201) → 경험 1.0, 하지만 추가 84분."""
    return [_tour_item(f"far-{c}", f"{c}궁터", 0.0225, "A0201") for c in "ABCDE"]


def _near_low_experience_items():
    """F, G: 카테고리 없이 이름 키워드("역사")만 → 경험 0.805, 추가 5분."""
    return [_tour_item(f"near-{c}", f"{c}역사길", 0.0020, None) for c in "FG"]


def _build_scenario(
    monkeypatch,
    *,
    items,
    limit: int | None,
    has_neighbors: bool = True,
    transport_mode: str | None = None,
    neighbor_coords_missing: bool = False,
):
    """create_request → score_routes를 가짜 저장소로 이어서 돌릴 수 있는 서비스를 만든다."""
    from app.domains.recommendation import route as route_module

    db = MagicMock()
    svc = RecommendationService(db)
    user = _user()

    trip_place_id, trip_id = uuid4(), uuid4()
    origin_id, prev_id, next_id = uuid4(), uuid4(), uuid4()
    tp = SimpleNamespace(id=trip_place_id, trip_id=trip_id, place_id=origin_id, position=2)
    trip = SimpleNamespace(
        id=trip_id,
        user_id=user.id,
        travel_date=None,
        transport_mode=transport_mode,
        extra_time_limit_minutes=limit,
    )
    prev_tp = SimpleNamespace(place_id=prev_id, position=1)
    next_tp = SimpleNamespace(place_id=next_id, position=3)

    coords: dict = {origin_id: _ORIGIN}
    if not neighbor_coords_missing:
        coords[prev_id] = _PREV
        coords[next_id] = _NEXT
    names: dict = {origin_id: "원래장소", prev_id: "앞장소", next_id: "뒤장소"}

    svc.repo.get_trip_place = MagicMock(return_value=tp)
    svc.repo.get_trip_owned = MagicMock(return_value=trip)
    svc.repo.get_experience_tag_code_map = MagicMock(return_value={"history_culture": 1})
    svc.repo.list_trip_place_ids = MagicMock(return_value={origin_id, prev_id, next_id})
    svc.repo.get_places_map = MagicMock(
        return_value={pid: SimpleNamespace(name=n) for pid, n in names.items()}
    )
    svc.repo.list_nearby_recommendable_places = MagicMock(return_value=[])
    svc.repo.list_experience_tags_for_places = MagicMock(return_value={})
    svc.repo.upsert_place_experience_tags = MagicMock()
    svc.repo.neighbors = MagicMock(
        return_value=(prev_tp, next_tp) if has_neighbors else (None, None)
    )
    svc.places.get_by_sources = MagicMock(return_value={})
    svc.places.get_by_ids = MagicMock(return_value={})

    def _get_or_create(**kwargs):
        place = SimpleNamespace(id=uuid4())
        coords[place.id] = (kwargs["latitude"], kwargs["longitude"])
        names[place.id] = kwargs["name"]
        return place

    svc.places.get_or_create = MagicMock(side_effect=_get_or_create)

    monkeypatch.setattr(candidate_pipeline, "fetch_nearby_places", lambda *a, **k: list(items))
    monkeypatch.setattr(
        candidate_pipeline, "get_spots_and_items_for_codes", lambda *a, **k: ([], {}, False)
    )
    coord_lookup = lambda db_, place_id: coords.get(place_id)  # noqa: E731
    monkeypatch.setattr("app.domains.recommendation.service.get_place_coords", coord_lookup)
    monkeypatch.setattr(route_module, "get_place_coords", coord_lookup)
    # 경로 캐시는 비어 있고 쓰기도 하지 않는다 — 매번 직선거리로 새로 계산된다.
    svc.routes._get_cache = MagicMock(return_value=None)
    svc.routes._put_cache = MagicMock()

    saved: dict = {}

    def _create_request_with_candidates(tp_id, mode, status, rows):
        request = SimpleNamespace(id=uuid4(), trip_place_id=tp_id, status=status)
        saved["request"] = request
        saved["rows"] = rows
        return request

    svc.repo.create_request_with_candidates = MagicMock(
        side_effect=_create_request_with_candidates
    )

    def run_create(purpose_tag_ids=(1,)):
        return svc.create_request(
            trip_place_id, user, purpose_tag_ids=list(purpose_tag_ids), search_mode="default"
        )

    def saved_names() -> list[str]:
        return [names[row["candidate_place_id"]] for row in saved["rows"]]

    def run_score_routes() -> list[dict]:
        request = saved["request"]
        cands = [
            SimpleNamespace(
                id=uuid4(),
                candidate_place_id=row["candidate_place_id"],
                experience_score=row["experience_score"],
                congestion_level=row["congestion_level"],
                feasibility_status=row["feasibility_status"],
            )
            for row in saved["rows"]
        ]
        svc.repo.get_request = MagicMock(return_value=request)
        svc.repo.list_candidates = MagicMock(return_value=cands)
        svc.repo.get_place = MagicMock(
            side_effect=lambda pid: SimpleNamespace(name=names[pid]) if pid in names else None
        )
        svc.repo.upsert_ranking = MagicMock(side_effect=lambda row: row)
        svc.repo.upsert_route = MagicMock(side_effect=lambda row: row)
        svc.repo.upsert_reason = MagicMock(side_effect=lambda row: row)
        return svc.score_routes(
            request.id, user, transport_mode=None, extra_time_limit_minutes=None
        )["candidates"]

    return SimpleNamespace(
        svc=svc,
        run_create=run_create,
        saved_names=saved_names,
        run_score_routes=run_score_routes,
    )


def test_reachable_candidates_survive_when_top_experience_ones_exceed_limit(monkeypatch):
    """재현(테스트 1): 허용 20분·도보·통과 후보 7곳. A~E는 경험이 높지만 한도 초과,
    F·G는 경험이 낮지만 추가 5분 — 화면에 F와 G가 나와야 한다(수정 전에는 0곳)."""
    scenario = _build_scenario(
        monkeypatch,
        items=_far_high_experience_items() + _near_low_experience_items(),
        limit=20,
    )

    result = scenario.run_create()
    scored = scenario.run_score_routes()
    shown = [c["placeName"] for c in scored if c["isEligible"]]

    assert result["status"] == "success"
    assert sorted(shown) == ["F역사길", "G역사길"]
    assert all(c["extraMinutes"] == 5 for c in scored if c["isEligible"])


def _walk_leg_spy(scenario, monkeypatch):
    spy = MagicMock(wraps=scenario.svc.routes.estimate_walk_leg)
    monkeypatch.setattr(scenario.svc.routes, "estimate_walk_leg", spy)
    return spy


def test_no_limit_keeps_previous_behavior(monkeypatch):
    """테스트 2: 허용시간이 없으면("경험 우선") 미리 거르지 않는다 — 경험 점수 상위 5곳(A~E)."""
    scenario = _build_scenario(
        monkeypatch,
        items=_far_high_experience_items() + _near_low_experience_items(),
        limit=None,
    )
    spy = _walk_leg_spy(scenario, monkeypatch)

    result = scenario.run_create()

    assert sorted(scenario.saved_names()) == [f"{c}궁터" for c in "ABCDE"]
    assert result["excludedCount"] == 0
    spy.assert_not_called()


def test_all_over_limit_is_no_candidate_without_error(monkeypatch):
    """테스트 3: 모든 후보가 한도를 넘으면 오류 없이 no_candidate."""
    scenario = _build_scenario(monkeypatch, items=_far_high_experience_items(), limit=20)

    result = scenario.run_create()

    assert result["status"] == "no_candidate"
    assert result["candidateCount"] == 0
    assert result["excludedCount"] == 5


def test_no_neighbors_keeps_previous_behavior(monkeypatch):
    """테스트 4: 앞뒤 장소가 없으면 추가시간 0 — 수정 전처럼 경험 상위 5곳, 구간 계산 없음."""
    scenario = _build_scenario(
        monkeypatch,
        items=_far_high_experience_items() + _near_low_experience_items(),
        limit=20,
        has_neighbors=False,
    )
    spy = _walk_leg_spy(scenario, monkeypatch)

    scenario.run_create()

    assert sorted(scenario.saved_names()) == [f"{c}궁터" for c in "ABCDE"]
    spy.assert_not_called()


def test_neighbor_coords_missing_keeps_previous_behavior(monkeypatch):
    """앞뒤 장소 좌표가 없으면 경로 없음(route_unavailable) — 미리 빼지 않고 지금처럼
    route-scores가 부적격 처리한다."""
    scenario = _build_scenario(
        monkeypatch,
        items=_far_high_experience_items() + _near_low_experience_items(),
        limit=20,
        neighbor_coords_missing=True,
    )

    result = scenario.run_create()
    scored = scenario.run_score_routes()

    assert result["status"] == "success"
    assert sorted(scenario.saved_names()) == [f"{c}궁터" for c in "ABCDE"]
    assert {c["exclusionReason"] for c in scored} == {"route_unavailable"}


def test_non_walk_mode_keeps_previous_behavior(monkeypatch):
    """도보가 아니면 미리 거르지 않는다(외부 길찾기 호출을 늘리지 않음)."""
    scenario = _build_scenario(
        monkeypatch,
        items=_far_high_experience_items() + _near_low_experience_items(),
        limit=20,
        transport_mode="car",
    )
    spy = _walk_leg_spy(scenario, monkeypatch)

    scenario.run_create()

    assert sorted(scenario.saved_names()) == [f"{c}궁터" for c in "ABCDE"]
    spy.assert_not_called()


def test_candidate_exactly_at_limit_is_kept(monkeypatch):
    """추가시간이 허용시간과 정확히 같으면(20분 = 20분) 남고, 21분이면 빠진다."""
    exact = _tour_item("exact", "정확궁터", 0.0060, "A0201")
    over = _tour_item("over", "초과궁터", 0.0062, "A0201")
    scenario = _build_scenario(monkeypatch, items=[exact, over], limit=20)

    scenario.run_create()
    scored = scenario.run_score_routes()

    assert scenario.saved_names() == ["정확궁터"]
    assert scored[0]["extraMinutes"] == 20
    assert scored[0]["isEligible"] is True


@pytest.mark.parametrize("dlat", [0.0, 0.0020, 0.0040, 0.0060, 0.0062, 0.0100, 0.0225])
@pytest.mark.parametrize("limit", [5, 10, 20, 30])
def test_prefilter_agrees_with_score_routes_limit_check(monkeypatch, dlat, limit):
    """좌표가 같으면 미리 거르기(create_request)와 score_routes의 한도 판정이 항상 같다."""
    item = _tour_item("c", "후보궁터", dlat, "A0201")

    # score_routes가 내는 추가시간(허용시간 없이 계산 — 미리 거르기가 일어나지 않는다)
    reference = _build_scenario(monkeypatch, items=[item], limit=None)
    reference.run_create()
    extra = reference.run_score_routes()[0]["extraMinutes"]

    # 같은 후보·같은 좌표로 허용시간을 걸었을 때
    scenario = _build_scenario(monkeypatch, items=[item], limit=limit)
    result = scenario.run_create()
    kept_by_prefilter = result["candidateCount"] == 1

    eligible_by_score_routes = compute_route_score(
        extra_minutes=extra, limit_minutes=limit, feasibility_status="UNKNOWN", route_available=True
    ).is_eligible
    assert kept_by_prefilter == eligible_by_score_routes
    if kept_by_prefilter:
        assert scenario.run_score_routes()[0]["isEligible"] is True


def test_create_request_no_candidate_status_when_all_filtered(monkeypatch):
    db = MagicMock()
    svc = RecommendationService(db)
    user = _user()
    trip_place_id = _setup_common(svc, user, monkeypatch)

    monkeypatch.setattr(candidate_pipeline, "fetch_nearby_places", lambda *a, **k: [])
    saved_request = SimpleNamespace(id=uuid4())
    svc.repo.create_request_with_candidates = MagicMock(return_value=saved_request)

    result = svc.create_request(trip_place_id, user, purpose_tag_ids=None, search_mode="default")

    assert result["status"] == "no_candidate"
    assert result["candidateCount"] == 0
