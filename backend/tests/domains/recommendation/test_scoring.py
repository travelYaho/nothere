"""경로 점수 단위 테스트."""
from app.domains.recommendation.scoring import (
    baseline_seconds_from_legs,
    build_reason_text,
    compute_extra_minutes,
    compute_route_score,
    route_score_from_extra,
)


def test_extra_time_exceeded():
    result = compute_route_score(
        extra_minutes=20,
        limit_minutes=15,
        feasibility_status="OPEN_CONFIRMED",
        route_available=True,
    )
    assert result.is_eligible is False
    assert result.exclusion_reason == "extra_time_exceeded"
    assert result.route_score > 0


def test_route_unavailable():
    result = compute_route_score(
        extra_minutes=None,
        limit_minutes=15,
        feasibility_status="OPEN_CONFIRMED",
        route_available=False,
    )
    assert result.exclusion_reason == "route_unavailable"
    assert result.route_score == 0.0


def test_happy_path_route_score():
    result = compute_route_score(
        extra_minutes=5,
        limit_minutes=15,
        feasibility_status="OPEN_CONFIRMED",
        route_available=True,
    )
    assert result.is_eligible is True
    assert result.route_score > 0.7


def test_route_score_zero_extra():
    assert route_score_from_extra(0, 15) == 1.0


# —— 추가시간 계산(score_routes·도보 미리 거르기 공용) ——

def test_compute_extra_minutes_no_neighbors_is_zero():
    result = compute_extra_minutes(
        has_prev=False, has_next=False, prev_leg_seconds=None, next_leg_seconds=None,
        baseline_seconds=0,
    )
    assert (result.extra_minutes, result.travel_minutes, result.route_available) == (0, 0, True)


def test_compute_extra_minutes_missing_leg_is_unavailable():
    result = compute_extra_minutes(
        has_prev=True, has_next=True, prev_leg_seconds=600, next_leg_seconds=None,
        baseline_seconds=300,
    )
    assert result.route_available is False
    assert result.extra_minutes is None


def test_compute_extra_minutes_never_negative():
    result = compute_extra_minutes(
        has_prev=True, has_next=True, prev_leg_seconds=60, next_leg_seconds=60,
        baseline_seconds=900,
    )
    assert result.extra_minutes == 0
    assert result.travel_minutes == 2


def test_baseline_counts_missing_leg_as_zero():
    assert baseline_seconds_from_legs(None, 120) == 120


# —— 추천 이유 문장 ——

def _reason(extra, level):
    return build_reason_text(
        original_name="경복궁", candidate_name="운현궁", extra_minutes=extra, congestion_level=level
    )


def test_reason_low():
    assert _reason(10, "low") == (
        "경복궁 대신 방문할 수 있는 곳으로 운현궁을(를) 추천합니다. "
        "추가 이동시간은 약 10분으로 예상됩니다. 방문일의 예상 집중도는 낮은 편입니다."
    )


def test_reason_mid():
    assert _reason(10, "mid").endswith("방문일의 예상 집중도는 보통입니다.")


def test_reason_unknown():
    assert _reason(10, "unknown").endswith("예상 집중도 정보는 없습니다.")


def test_reason_zero_extra():
    assert "이동시간은 거의 늘지 않을 것으로 예상됩니다." in _reason(0, "low")


def test_reason_route_unavailable_does_not_claim_zero():
    text = _reason(None, "low")
    assert "추가 이동시간은 계산할 수 없습니다." in text
    assert "0분" not in text and "거의 늘지" not in text


def test_reason_has_no_unbacked_claims():
    for extra, level in [(0, "low"), (5, "mid"), (None, "unknown")]:
        text = _reason(extra, level)
        assert "유사한 경험" not in text
        assert "적합도" not in text
        assert "적합합니다" not in text
