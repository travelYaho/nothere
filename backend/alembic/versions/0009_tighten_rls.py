"""RLS 정책 최소 권한 정리

Revision ID: 0009_tighten_rls
Revises: 0008_place_district_codes
Create Date: 2026-12-27

프론트는 Supabase 를 Auth 로만 쓰고 데이터는 전부 FastAPI 를 거친다. 그래서 PostgREST 로
열려 있던 공개 SELECT 정책(share_link, guide_entry)은 필요가 없어 제거한다.

rls.sql 은 수동 실행이라 빠졌을 수 있으므로 모든 서비스 테이블의 RLS 도 여기서 켠다
(이미 켜져 있으면 변화 없음). FastAPI 는 테이블 소유자(postgres)로 접속해 영향받지 않는다.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0009_tighten_rls"
down_revision: Union[str, Sequence[str], None] = "0008_place_district_codes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = (
    "profile",
    "trip",
    "trip_place",
    "trip_place_purpose",
    "trip_preferred_experience",
    "trip_place_analysis",
    "recommendation_request",
    "recommendation_candidate",
    "recommendation_ranking",
    "recommendation_route",
    "recommendation_reason",
    "replacement",
    "recommendation_interaction",
    "share_link",
    "guide_entry",
    "user_long_term_preference",
    "api_fetch_log",
    "place",
    "region",
    "experience_tag",
    "concentration_spot",
    "place_concentration_mapping",
    "route_cache",
    "place_experience_tag",
    "alembic_version",
    "guide_like",
)


def upgrade() -> None:
    for table in _TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;")
    op.execute('DROP POLICY IF EXISTS "share_link_select_active_token" ON public.share_link;')
    op.execute('DROP POLICY IF EXISTS "guide_entry_select_public" ON public.guide_entry;')


def downgrade() -> None:
    # 공개 정책을 되살리거나 RLS 를 끄면 데이터가 다시 노출되므로 되돌리지 않는다.
    pass
