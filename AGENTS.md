# AGENTS.md - 민원알리미 (minwon-alimi) 개발 가이드

## 1. 프로젝트 개요
- **프로젝트명:** 민원알리미 (`minwon-alimi`)
- **목표:** 네이버 카페 및 아파트너의 민원 게시판 새 글을 주기적으로(목표 10분) 수집하여 무료로 알림(카카오톡 등)을 발송한다.
- **비용 원칙:** 실행(GitHub Actions, public 저장소), 큐/상태(Supabase Free Tier), 발송(카카오 API / 메신저봇R) 모두 0원 구성을 유지한다.
- **확장성:** 코드 수정 없이 `config/routing_rules.json` 설정만으로 원하는 방/채널로 알림을 라우팅한다.

### 1-1. 알려진 제약 (설계 시 항상 고려)
- **스케줄 지연:** GitHub Actions `schedule`은 최선 노력(best-effort) 실행이다. 10~30분 이상 지연·누락될 수 있으므로 "10분 보장"을 전제로 로직을 짜지 않는다 (누락 구간이 생겨도 다음 실행에서 따라잡아야 한다).
- **예약 실행 비활성화:** public 저장소는 60일간 활동이 없으면 예약 워크플로우가 비활성화된다. 운영 가이드에 재활성화 절차를 둔다.
- **public 저장소:** 코드·로그가 공개된다. 상태(state)는 저장소에 커밋하지 않고 Supabase에 저장하며, 로그에 개인정보·민감정보를 출력하지 않는다.
- **해외 IP:** Actions 러너는 해외 IP이므로 네이버/아파트너에서 차단·쿠키 조기 만료가 발생할 수 있다. 인증 실패는 정상 시나리오로 취급하고 처리한다.
- **비공식 연동:** 네이버 카페 내부 API와 메신저봇R은 비공식이다. 사양 변경·계정 제재 위험이 있으므로 연동부는 반드시 어댑터로 격리한다.
- **카카오 공식 API 한계:** "나에게 보내기"/친구 대상만 가능하며 단톡방 발송은 불가. 단톡방은 메신저봇R 경로로만 지원한다.
- **텔레그램:** 공식 Bot API로 Actions에서 그룹에 직접 발송한다(공기계 불필요). 봇 토큰이 API 주소에 들어가므로 오류 메시지·로그에 주소를 남기지 않는다.

## 2. 기술 스택 및 환경
- **Language:** Python 3.11+ (수집·라우팅), JavaScript/Rhino (메신저봇R 스크립트)
- **HTTP Client:** `httpx` (경량 API 호출 우선, Selenium 지양)
- **Test:** `pytest`, `pytest-mock`, `respx`(httpx 모킹) — 사용자 규칙의 Jest/Vitest는 Python 프로젝트 특성상 pytest로 대체한다.
- **Scheduler:** GitHub Actions (`cron: '*/10 * * * *'`, UTC 기준), `concurrency` 그룹으로 중복 실행 방지
- **Queue / State:** Supabase REST API (`notification_queue`, `collector_state`, `bot_heartbeat`, `error_alert_log` 테이블)
- **Timezone:** 저장은 UTC(ISO 8601, tz-aware), 메시지 표시는 KST(Asia/Seoul)

## 3. 아키텍처 원칙 (Clean Architecture)

의존 방향: `entrypoints → usecases → domain ← ports ← infrastructure`
(Domain은 어떤 외부 라이브러리·Infrastructure에도 의존하지 않는다.)

### 3-1. 디렉터리 구조
```
src/
  domain/            # 순수 모델·규칙 (I/O 없음)
    post.py          # Post (불변 dataclass)
    routing.py       # RoutingRule, 라우팅 판단 로직
    message.py       # 메시지 포맷팅(요약 100자, KST 변환)
    errors.py        # BusinessError 계열
  ports/             # 인터페이스 (ABC / Protocol)
    collector.py     # CollectorPort.fetch_recent_posts(known_ids) -> list[Post] (None=미초기화)
    notifier.py      # NotifierPort.send(message, target) -> SendResult
    state_repo.py    # StateRepository (본 글 ID 조회/저장)
    alert.py         # AdminAlertPort
  usecases/
    collect_and_dispatch.py   # 수집 → 신규 판별 → 라우팅 → 발송 → 상태 저장
  infrastructure/
    collectors/      # NaverCafeCollector, ApartnerCollector
    notifiers/       # ConsoleNotifier (dry-run)
    supabase/        # SupabaseQueueNotifier(메신저봇R 큐), RecordedNotifier(직접 발송 + 큐 기록으로 중복 방지)
    kakao/           # 나에게 보내기 (memo_delivery)
    telegram/        # Bot API (telegram_delivery)
    repositories/    # SupabaseStateRepository
    config/          # routing_rules.json 로더 + 스키마 검증
  entrypoints/
    run.py           # 의존성 조립(Composition Root) 후 UseCase 실행
bot/
  messenger_bot_r.js # 공기계 폴링·발송 스크립트
config/
  routing_rules.json
  routing_rules.schema.json
tests/
  unit/ integration/ fixtures/
```

### 3-2. 계층별 책임
1. **Domain**
   - `Post`: `source`, `post_id`, `title`, `author`, `content_summary`, `url`, `created_at`(UTC).
   - 라우팅 판단(`source`, `keywords`, `exclude_keywords`, 매칭 대상 필드)과 메시지 포맷팅은 Domain의 순수 함수로 둔다.
2. **UseCase (`CollectAndDispatch`)**
   - Port에만 의존. 소스별 수집 실패는 격리하여 다른 소스 처리를 계속한다.
   - 상태 저장은 발송(큐 적재) 성공 이후에 수행한다 (at-least-once + 큐 UNIQUE 제약으로 중복 제거).
3. **Infrastructure**
   - Collector: 브라우저 `User-Agent` 필수, 상세 본문 수집 시 1~2초 지연, 타임아웃·재시도(지수 백오프) 설정.
   - 외부 응답(JSON/HTML)은 Infrastructure에서 `Post`로 변환하며 외부 DTO를 Domain으로 넘기지 않는다.
4. **Entrypoint**
   - 환경변수 로딩, 의존성 조립, 종료 코드 결정만 담당. 비즈니스 로직 금지.

## 4. 신규 글 판별 및 중복 방지
- `last_id` 단일 비교 대신, 최근 N개(기본 30)를 가져와 `collector_state`의 "최근 본 ID 집합"과 대조한다 (삭제·순서 변경·누락 실행 대응).
- **첫 실행(부트스트랩):** 해당 소스의 상태가 없으면 현재 글 ID만 저장하고 알림은 보내지 않는다.
- `notification_queue`에 `UNIQUE(source, post_id, target_id)` 제약을 둔다. 중복 INSERT는 충돌 무시(`on_conflict` + `ignore-duplicates`)로 처리한다.

## 5. 라우팅 설정 (`config/routing_rules.json`)
- 실행 시작 시 JSON Schema(`config/routing_rules.schema.json`)로 검증하고, 실패 시 발송 없이 관리자 알림 후 종료한다.
- 실제 설정에는 카카오톡 방 이름이 들어가므로 **커밋하지 않는다** (`.gitignore`). 저장소에는 `config/routing_rules.example.json`만 두고, Actions에서는 Secret `ROUTING_RULES_JSON`의 내용을 사용한다.
- 스키마는 구조(필드 오타, 허용 값, 시간 형식)를, Domain(`RoutingConfig`)은 의미(정의되지 않은 대상 참조, 규칙 이름 중복)를 검증한다.
- 예시:
```json
{
  "targets": {
    "apt_group": { "type": "messenger_bot_r", "room": "우리아파트 민원방" },
    "admin_me":  { "type": "kakao_memo" }
  },
  "rules": [
    {
      "name": "주차 민원",
      "source": "naver_cafe",
      "match_fields": ["title", "content_summary"],
      "keywords": ["주차", "차량"],
      "exclude_keywords": ["공지"],
      "targets": ["apt_group"]
    },
    { "name": "전체", "source": "*", "keywords": [], "targets": ["admin_me"] }
  ],
  "quiet_hours": { "start": "23:00", "end": "07:00", "mode": "defer" }
}
```
- `keywords`가 비어 있으면 해당 소스의 모든 글에 매칭. 매칭은 대소문자·공백 정규화 후 부분 일치.

## 6. 큐 처리 (메신저봇R)
- 상태: `PENDING → PROCESSING → SENT` / 실패 시 `FAILED`.
- 봇은 항목을 가져갈 때 `PENDING`인 행만 `PROCESSING`으로 조건부 업데이트하여 선점(중복 발송 방지)한다.
- 컬럼: `retry_count`, `locked_at`, `last_error`. `PROCESSING`이 10분 이상 지속되면 `PENDING`으로 복구, `retry_count >= 3`이면 `FAILED`.
- 봇은 주기적으로 `bot_heartbeat`를 갱신한다. Collector 실행 시 heartbeat가 30분 이상 끊겼거나 `PENDING`이 임계치 이상 쌓이면 관리자 알림.
- 한 번에 많은 글이 몰리면(예: 5건 초과) 묶음 메시지로 발송한다.

## 7. 보안 및 운영 규칙
- 쿠키(`NID_AUT`, `NID_SES`), 아파트너 토큰, Supabase 키 등 민감 정보는 하드코딩 금지 (`.env` 및 GitHub Secrets 사용, `.env`는 `.gitignore`).
- **Supabase 키 분리:** Actions는 `service_role` 키, 공기계 봇은 `anon` 키 + RLS(큐 조회·상태 갱신·heartbeat만 허용). 공기계에 `service_role` 키를 두지 않는다.
- 로그에 작성자명·본문·토큰을 출력하지 않는다 (필요 시 마스킹).
- **예외 분리:** `BusinessError`(파싱 실패, 설정 오류 등)와 `ExternalSystemError`(네트워크, 401/403 인증 만료 등)를 구분한다. (내장 `SystemError`와 이름 충돌을 피한다)
- **관리자 에러 알림:** 동일 에러 키(소스+에러유형)는 `error_alert_log` 기준 12시간에 1회만 발송하고, 복구 시 "복구됨" 알림을 1회 보낸다.
  - 채널은 카카오톡 "나에게 보내기" 고정이며, 발송 실패 시 종료 코드 1로 GitHub Actions 실패 메일이 예비 채널이 된다.
  - 기록은 발송 성공 후에만 저장한다 (발송 실패 시 다음 실행에서 재시도).
  - 카카오 토큰은 환경변수가 아닌 Supabase `kakao_token` 테이블(service_role 전용)에 두고 실행 시 자동 갱신한다. 최초 1회 로컬에서 `python -m src.entrypoints.kakao_login`으로 동의·저장한다 (Redirect URI `http://localhost:8765/callback`, 동의 항목 `talk_message`).

## 8. 환경변수
| 이름 | 사용처 |
|---|---|
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | Actions (secret key `sb_secret_…`, 브라우저 User-Agent로 보내면 거부됨) |
| `SUPABASE_ANON_KEY` | 공기계 봇 (publishable key, RPC `claim_notifications`·`complete_notification`·`record_heartbeat`만 허용) |
| `SUPABASE_DB_PASSWORD` | 로컬 마이그레이션 적용 전용 (Session pooler 접속, Actions·공기계에 두지 않음) |
| `NAVER_CAFE_ID`, `NAVER_MENU_ID` | Naver Collector (카페 **숫자** ID와 게시판 ID, 필수) |
| `NAVER_CAFE_URL_NAME` | 선택. 카페 영문 이름. 있으면 알림 링크를 공유 링크 형식(`cafe.naver.com/{이름}/{글번호}`)으로 만든다 (카카오톡 인앱 브라우저는 PC 웹 주소 `ca-fe/cafes/...`를 열지 못함) |
| `NAVER_NID_AUT`, `NAVER_NID_SES` | Naver Collector (선택. 둘 다 있으면 요약 수신, 없거나 만료되면 제목만) |
| `APARTNER_BASE_URL`, `APARTNER_ID`, `APARTNER_PASSWD` | Apartner Collector (단지 주소는 공개 저장소에 노출하지 않도록 환경변수로 받음. 매 실행 로그인 화면(`/v2/login`) 스크립트에서 Next.js 서버 액션 `loginAction` ID를 찾아 로그인, 세션 쿠키 `hp_access_token`) |
| `KAKAO_REST_API_KEY` | 카카오 "나에게 보내기" (관리자 알림 + `kakao_memo` 대상). 없으면 관리자 알림은 로그로만 출력 |
| `KAKAO_CLIENT_SECRET` | 선택. 카카오 앱에서 Client Secret을 켠 경우만 |
| `TELEGRAM_BOT_TOKEN` | 텔레그램 대상(`type: telegram`, `chat_id`) 발송. 라우팅에 telegram 대상이 있는데 없으면 설정 오류(종료 코드 2). chat_id는 `python -m src.entrypoints.telegram_chat_id`로 확인 |
| `ROUTING_RULES_JSON` | 라우팅 설정 JSON 본문 (Actions용, 없으면 `config/routing_rules.json` 파일 사용) |

## 9. 개발 워크플로우
- **TDD:** 테스트 먼저 작성 (성공·실패·엣지 케이스). 외부 HTTP는 `respx`, Port는 mock/fake로 대체한다. 실제 응답 샘플은 개인정보를 제거해 `tests/fixtures/`에 둔다.
- 로컬 실행(dry-run, 외부 연동 없음):
  `python -m src.entrypoints.run --dry-run --sample tests/fixtures/sample_posts.json --config config/routing_rules.example.json`
  - `--sample`은 `--dry-run`에서만 허용한다. 샘플 글이 실제 `collector_state`·큐에 들어가면 첫 실제 실행에서 대량 오발송이 난다.
  - `.env`는 자동으로 읽되 이미 설정된 환경변수를 덮지 않는다 (`--no-dotenv`로 끔).
- Supabase 실제 연동 테스트: `$env:MINWON_LIVE_TESTS = "1"; python -m pytest tests/integration` (테스트 데이터는 자동 삭제)
- DB 스키마 변경은 `supabase/migrations/NNNN_*.sql`로 추가하고, SQL Editor 또는 Session pooler(IPv4) 접속으로 적용한다. Direct connection은 IPv6 전용이라 국내 가정망에서 접속되지 않을 수 있다.
  - `--now 2026-11-30T23:30:00+09:00`처럼 기준 시각을 지정해 방해 금지 시간 동작을 확인할 수 있다.
  - 종료 코드: 0 정상(소스 실패가 카카오 관리자 알림으로 전달된 경우 포함), 1 관리자 알림 발송 실패 또는 카카오 미설정 상태의 소스 실패, 2 설정·인자 오류.
- 커밋 메시지는 한국어(UTF-8, PowerShell에서는 파일 + `git commit -F`), PR 제목은 영어.
- 작업 완료 시 `STATE.md`(현재 상태)와 `PLAN.md`(다음 계획)를 갱신하고, 노션 작업 DB에도 동일 내용을 기록한다.

### 9-1. STATE.md / PLAN.md 형식
```
## YYYY-MM-DD
- 완료: ...
- 진행 중: ...
- 이슈/결정: ...
- 다음: ...
```
