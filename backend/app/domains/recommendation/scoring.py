"""경로(거리·추가시간) 점수 및 경로 기준 제외 판정."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any


@dataclass
class RouteScoreResult:
    route_score: float
    is_eligible: bool
    exclusion_reason: str | None
    snapshot: dict[str, Any]


@dataclass
class ExtraTimeResult:
    extra_minutes: int | None
    travel_minutes: int | None
    route_available: bool


def baseline_seconds_from_legs(
    prev_leg_seconds: int | None, next_leg_seconds: int | None
) -> int:
    """원래 장소의 앞뒤 구간 합. 구할 수 없는 구간(None)은 0초로 친다(기존 score_routes 규칙)."""
    return (prev_leg_seconds or 0) + (next_leg_seconds or 0)


def compute_extra_minutes(
    *,
    has_prev: bool,
    has_next: bool,
    prev_leg_seconds: int | None,
    next_leg_seconds: int | None,
    baseline_seconds: int,
) -> ExtraTimeResult:
    """후보로 바꿨을 때의 추가 이동시간(분)과 후보 앞뒤 이동시간(분).

    score_routes(경로 점수)와 create_request(도보 미리 거르기)가 같은 규칙을 쓰도록 한 곳에
    둔다. 앞/뒤 장소가 있는데 그 구간을 구할 수 없으면(None) 경로 없음으로 본다. 앞뒤 장소가
    둘 다 없으면 추가시간 0이다.
    """
    if not has_prev and not has_next:
        return ExtraTimeResult(extra_minutes=0, travel_minutes=0, route_available=True)
    if (has_prev and prev_leg_seconds is None) or (has_next and next_leg_seconds is None):
        return ExtraTimeResult(extra_minutes=None, travel_minutes=None, route_available=False)
    new_seconds = (prev_leg_seconds or 0) + (next_leg_seconds or 0)
    return ExtraTimeResult(
        extra_minutes=max(0, int(round((new_seconds - baseline_seconds) / 60.0))),
        travel_minutes=int(round(new_seconds / 60.0)),
        route_available=True,
    )


def route_score_from_extra(extra_minutes: int, limit_minutes: int | None) -> float:
    """추가 이동시간이 적을수록 높은 점수. limit 대비 비율."""
    if limit_minutes is None or limit_minutes <= 0:
        limit = 30
    else:
        limit = limit_minutes
    if extra_minutes <= 0:
        return 1.0
    ratio = extra_minutes / float(limit)
    if ratio >= 1.0:
        return max(0.0, 1.0 - min(ratio, 2.0) * 0.5)
    return max(0.0, 1.0 - ratio * 0.5)


def compute_route_score(
    *,
    extra_minutes: int | None,
    limit_minutes: int | None,
    feasibility_status: str,
    route_available: bool,
) -> RouteScoreResult:
    """거리/경로 점수만 계산. 최종 합산(total)과 순위는 하지 않는다."""
    if not route_available or extra_minutes is None:
        return RouteScoreResult(
            route_score=0.0,
            is_eligible=False,
            exclusion_reason="route_unavailable",
            snapshot={"route_available": False},
        )

    if feasibility_status == "CLOSED":
        return RouteScoreResult(
            route_score=0.0,
            is_eligible=False,
            exclusion_reason="closed",
            snapshot={"feasibilityStatus": feasibility_status},
        )

    r_score = route_score_from_extra(extra_minutes, limit_minutes)
    exclusion: str | None = None
    eligible = True
    if limit_minutes is not None and extra_minutes > limit_minutes:
        eligible = False
        exclusion = "extra_time_exceeded"

    snapshot = {
        "routeScore": r_score,
        "extraMinutes": extra_minutes,
        "limitMinutes": limit_minutes,
        "feasibilityStatus": feasibility_status,
    }
    return RouteScoreResult(
        route_score=round(r_score, 4),
        is_eligible=eligible,
        exclusion_reason=exclusion,
        snapshot=snapshot,
    )


_CONGESTION_SENTENCE = {
    "low": "방문일의 예상 집중도는 낮은 편입니다.",
    "mid": "방문일의 예상 집중도는 보통입니다.",
    "medium": "방문일의 예상 집중도는 보통입니다.",
    "high": "방문일의 예상 집중도는 높은 편입니다.",
}
_CONGESTION_UNKNOWN_SENTENCE = "예상 집중도 정보는 없습니다."


def build_reason_text(
    *,
    original_name: str,
    candidate_name: str,
    extra_minutes: int | None,
    congestion_level: str,
) -> str:
    """실제로 계산한 값(추가 이동시간, 혼잡 등급)만 말한다.

    원래 장소와 후보를 비교한 계산은 없으므로 "유사한 경험"이라고 쓰지 않는다. 경로를 구할
    수 없으면(extra_minutes=None) "0분"이나 "거의 늘지 않는다"고 쓰지 않는다.
    """
    if extra_minutes is None:
        travel = "추가 이동시간은 계산할 수 없습니다."
    elif extra_minutes <= 0:
        travel = "이동시간은 거의 늘지 않을 것으로 예상됩니다."
    else:
        travel = f"추가 이동시간은 약 {extra_minutes}분으로 예상됩니다."
    congestion = _CONGESTION_SENTENCE.get(congestion_level, _CONGESTION_UNKNOWN_SENTENCE)
    return (
        f"{original_name} 대신 방문할 수 있는 곳으로 {candidate_name}을(를) 추천합니다. "
        f"{travel} {congestion}"
    )


def to_decimal(value: float) -> Decimal:
    return Decimal(str(round(value, 4)))
