# 여기말GO 백엔드

FastAPI 기반 백엔드 서버

## 요구 사항

* Python 3.11+
* Supabase 프로젝트

  * PostgreSQL
  * Supabase Auth

## 로컬 실행

```bash
cd backend

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt

cp .env.example .env
```

프로젝트 실행에 필요한 환경 변수는 `.env.example`을 참고하여 `.env`에 설정합니다.

## DB 마이그레이션

```bash
cd backend
source .venv/bin/activate

alembic upgrade head
```

Supabase Dashboard SQL Editor에서 `supabase/rls.sql`도 실행해 RLS 정책을 적용하세요.

## 서버 실행

```bash
cd backend
source .venv/bin/activate

uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

요청 횟수 제한(rate limit)은 IP 기준이다(전역 120/분, 장소 검색 30/분).
외부 API 를 여러 번 부르는 분석·추천·직접 추가·공유 가이드 조회는 각각 30/분이다.
Render 에서는 `CF-Connecting-IP` 로 실제 클라이언트를 구분한다. 다른 프록시 뒤에 배포하면
`--proxy-headers --forwarded-allow-ips=<프록시 IP>` 옵션으로 실행해야 한다.
로컬에서 끄려면 `.env` 에 `RATE_LIMIT_ENABLED=false` 를 둔다.

서버 실행 후 다음 주소에서 상태 및 API 문서를 확인할 수 있습니다.

* Health Check: `http://localhost:8000/health` (DB 포함: `/health/db`)
* Swagger UI: `http://localhost:8000/docs`

운영 환경에서는 API 문서와 사설망 CORS 허용이 꺼진다. Render 는 자동으로 운영으로 인식하고,
다른 곳에 배포할 때는 `APP_ENV=production` 을 설정한다.

## 서버·DB 유휴 중단 방지

무료 플랜은 오래 접속이 없으면 Render 서버가 잠들고(15분) Supabase 프로젝트가 일시정지된다(약 7일).

| 방식 | 하는 일 |
| --- | --- |
| `app/core/keep_alive.py` | 서버가 켜져 있는 동안 10분마다 자기 공개 주소의 `/health/db` 를 호출한다. Render 에서 자동으로 켜진다 |
| `.github/workflows/keep-alive.yml` | 30분마다 밖에서 `/health/db` 를 호출한다. 서버가 내려갔으면 다시 깨우고, 응답이 없으면 실행이 실패로 남는다 |

* GitHub Actions 스케줄은 밀리거나 건너뛸 수 있다. 외부 호출을 더 확실히 하려면 UptimeRobot 에 HTTP 모니터로 `https://<백엔드 주소>/health/db` 를 5분 간격으로 등록한다. 서버나 DB 가 죽으면 메일로 알려 준다.
* 백엔드 주소가 바뀌면 GitHub 저장소 Settings > Secrets and variables > Actions > Variables 에 `BACKEND_URL` 을 설정한다.
* 워크플로는 기본 브랜치(`develop`)에 있어야 스케줄이 돈다.
* 끄려면 Render 환경변수에 `KEEP_ALIVE_ENABLED=false` 를 넣고 Actions 에서 워크플로를 비활성화한다.
* Render 무료 플랜은 워크스페이스당 월 750시간이다. 서버 하나를 한 달 내내 켜면 최대 744시간이라, 같은 워크스페이스에 무료 서버를 더 두면 한도를 넘는다.
* 이미 일시정지된 Supabase 프로젝트는 자동으로 살아나지 않는다. 대시보드에서 Restore 해야 한다.

## 인증

* 소셜(카카오) 로그인만 지원한다 — 첫 로그인이 곧 가입이다
* OAuth 프로필 보정: `POST /api/auth/ensure-profile` (카카오 등 소셜 첫 로그인)
* 로그인 / 로그아웃 / 토큰 갱신: 프론트엔드에서 Supabase Auth 사용
* 카카오 로그인 키는 백엔드 env가 아니라 Supabase Dashboard > Authentication > Providers > Kakao
* 카카오 연결 해제 웹훅: `GET|POST /api/auth/kakao/unlink` (카카오가 직접 호출, `KAKAO_ADMIN_KEY` 필요)
* 보호 API는 `Authorization: Bearer <access_token>` 필요

## 주요 API

* `GET /api/home` — 홈 요약 (진행 중/최근 일정)
* `GET|PATCH /api/users/me` — 내 프로필
* `GET|POST /api/schedules`, `GET|PATCH|DELETE /api/schedules/{id}` — 일정·장소 CRUD

## Health Check

```http
GET /health
```

정상 응답:

```json
{
  "status": "ok"
}
```

## 에러 응답

API 에러는 다음 형식으로 반환됩니다.

```json
{
  "code": "AUTH_TOKEN_INVALID",
  "message": "인증 토큰이 유효하지 않습니다."
}
```

## 테스트

```bash
cd backend
source .venv/bin/activate
pytest
```
