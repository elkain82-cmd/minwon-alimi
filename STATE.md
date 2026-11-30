# STATE.md - 민원알리미 진행 상태

## 2026-11-30
- 완료:
  - 0-1 GitHub public 저장소, 0-2 Supabase 프로젝트 생성
  - 0-3 네이버 카페 목록 API 검증: 로컬·해외 IP 모두 비로그인 200(요약 없음), 쿠키 사용 시 요약 15/15
  - 1단계 프로젝트 골격 (pyproject, venv, 디렉터리, pytest/ruff)
  - 2단계 Domain: `Post`, `RoutingRule`/`route`, 메시지 포맷팅(KST, 100자 요약, 6건 이상 묶음) — 테스트 49건 통과
  - 0-4 아파트너 검증: 로컬·해외 IP 모두 로그인 및 민원 목록 조회 성공
    - 로그인: `POST /v2/sign/in` (id, passwd, refer) → `{"result":"success"}`, 세션은 `ci_session` 쿠키
    - 목록: `/v2/board/lists/complaint` 서버 렌더링 HTML 표, 10건, 글 ID 내림차순
      - 열: 분류, 제목, 처리상태, 글쓴이, 조회수, 등록일(`YYYY.MM.DD`, 시각 없음)
      - 글 ID: `goList('complaint','{id}')`에서 추출
    - 상세: `/v2/board/view/complaint/{id}` — 등록 시각(`YYYY.MM.DD HH:MM:SS`), 본문(`contents-text-area`), 댓글 포함
- 진행 중:
  - 0-5 메신저봇R 단톡방 발송 테스트 (사용자)
- 이슈/결정:
  - 시스템 예외 이름을 `ExternalSystemError`로 변경 (내장 `SystemError` 충돌 회피)
  - KST는 `zoneinfo` 대신 고정 오프셋 사용 (Windows tzdata 의존성 회피, 한국은 서머타임 없음)
  - 알림 내용(제목만 / 요약 포함) 결정 대기 — Domain은 요약이 비어 있으면 줄을 생략하므로 어느 쪽이든 대응
  - 아파트너 목록에는 시각이 없으므로 신규 글만 상세 페이지를 추가 조회(1~2초 간격)해 등록 시각·본문을 얻는다
  - 아파트너는 매 실행마다 로그인하지 않고 `ci_session`을 저장해 재사용, 만료 시에만 재로그인
  - GitHub Secrets 등록: `APARTNER_ID`, `APARTNER_PASSWD`(운영 이름 그대로 사용), `PROBE_COOKIE`(검증용, 삭제 예정)
  - 채팅에 노출된 네이버 쿠키는 0단계 종료 후 로그아웃으로 무효화, `PROBE_COOKIE` 시크릿·probe 워크플로우 삭제 예정
- 다음: 3단계 라우팅 설정(`routing_rules.json` 스키마, 로더, 검증)

## 2026-11-30 (오후)
- 완료:
  - 3단계 라우팅 설정 — 테스트 누적 87건 통과
    - Domain `routing_config.py`: `Target`(messenger_bot_r는 room 필수), `QuietHours`(KST, 자정 넘김 지원), `RoutingConfig`(미정의 대상·규칙명 중복 검증, `targets_for`)
    - `config/routing_rules.schema.json`, `config/routing_rules.example.json`
    - `infrastructure/config/routing_rules_loader.py`: JSON 파싱 → 스키마 검증(모든 오류 위치를 한 번에 보고) → Domain 변환
- 진행 중:
  - 0-5 메신저봇R: 공기계 확보 후 진행 (본인 안드로이드폰 임시 테스트 가능, 운영은 별도 계정·번호 필요)
- 이슈/결정:
  - 실제 `config/routing_rules.json`은 방 이름 노출 방지를 위해 git 제외, Actions는 Secret `ROUTING_RULES_JSON` 사용
  - `KST` 상수를 `domain/kst.py`로 분리 (message, routing_config 공용)
  - 의존성 `jsonschema` 추가
- 다음: 4단계 Ports + UseCase(`CollectAndDispatch`) + dry-run 실행

## 2026-11-30 (오후 2)
- 완료:
  - 4단계 Ports + UseCase + dry-run — 테스트 누적 118건 통과
    - Domain `notification.py`: 대상별 알림 계획, dedup_key(`source:post_id:target`, 묶음은 `batch:target:해시`)
    - Ports: `CollectorPort`, `StateRepository`(None=미초기화), `NotifierPort`, `AdminAlertPort`
    - UseCase `CollectAndDispatch`: 부트스트랩, 신규 판별, 방해 금지 시간 보류, 소스별 실패 격리, 발송 성공 후에만 상태 저장, seen ID 300개 유지
    - dry-run: `SampleCollector`, `InMemoryStateRepository`, `ConsoleNotifier`, `src/entrypoints/run.py`
- 이슈/결정:
  - 발송 일부 실패 시 상태를 저장하지 않고 다음 실행에서 전체 재시도 → 큐 발송기는 dedup_key로 중복 차단, 카카오 직접 발송기는 중복 가능성 있음(8단계에서 처리)
  - 방해 금지 시간에는 상태를 저장하지 않으므로 그 사이 글이 목록 조회 범위(네이버 15건, 아파트너 10건)를 넘으면 누락 가능 — 6단계에서 조회 건수 조정 검토
  - 예상하지 못한 예외(코드 버그)는 삼키지 않고 그대로 전파
  - `message._format_batch`를 `format_batch`로 공개 (notification에서 재사용)
- 다음: 5단계 Supabase 연동 (테이블·RLS, `SupabaseStateRepository`, `SupabaseQueueNotifier`) — Supabase 키를 `.env`에 입력 필요

## 2026-11-30 (오후 3)
- 완료:
  - 5단계 Supabase 연동 — 단위 테스트 누적 146건 + 실제 연동 테스트 2건 통과
    - `supabase/migrations/0001_init.sql` 적용: 테이블 4개(RLS 켬, 정책 없음), 공기계용 RPC 3개(`claim_notifications`, `complete_notification`, `record_heartbeat`)
    - `infrastructure/supabase/`: `SupabaseRestClient`(실패는 `ExternalSystemError`), `SupabaseStateRepository`(행 없음=미초기화), `SupabaseQueueNotifier`(dedup_key 충돌 무시)
    - `infrastructure/config/env.py`: `.env` 로더(기존 환경변수 우선), `require_env`
    - `run.py` 실제 모드 조립 (수집기는 6단계 전까지 "미구현" 오류로 종료)
  - 실제 Supabase 확인
    - 상태 저장·조회 왕복, 같은 dedup_key 2회 적재 시 1행만 남음
    - 공개 키: 테이블 4개 직접 조회·삽입 모두 401, RPC 선점 1건 → 재선점 0건 → 완료 처리 후 SENT, heartbeat 204
- 이슈/결정:
  - `--sample`은 `--dry-run` 전용으로 제한 (샘플 ID가 실제 상태에 저장되면 첫 실제 실행에서 모든 글이 신규로 잡힘)
  - Supabase 프로젝트 지역은 ap-southeast-2(시드니). Direct connection은 IPv6 전용이라 Session pooler로 마이그레이션 적용
  - Supabase 기본 권한이 `authenticated`에도 함수 실행을 주므로 RPC 실행 권한을 명시적으로 회수 후 anon·service_role에만 부여
  - `kakao_memo` 대상은 8단계 발송기 구현 전까지 실제 모드에서 설정 오류로 막힘
- 다음: 6단계 수집기 (`NaverCafeCollector`, `ApartnerCollector`)
