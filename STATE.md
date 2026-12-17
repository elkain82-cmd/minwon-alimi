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

## 2026-12-01
- 완료:
  - 6단계 수집기 — 단위 테스트 누적 185건 + 실제 연동 테스트 4건 통과
    - `collectors/http.py`: 브라우저 UA, 15초 타임아웃, 리다이렉트 안 따라감, 네트워크·5xx만 지수 백오프 3회 재시도, 401/403·기타 4xx는 즉시 실패
    - `NaverCafeCollector`: 목록 API `pageSize=50`(API 최대), 블라인드·광고 항목 제외, 쿠키는 선택
    - `ApartnerCollector`: 매 실행 로그인 → 목록 HTML 파싱 → 새 글만 상세 조회(1.5초 간격, 시각·본문). 상세 실패 시 목록 날짜(0시)로 대체
    - `run.py` `build_collectors`: 소스별 필수 환경변수가 없으면 그 소스만 건너뜀
  - 실제 실행 확인 (운영 Supabase): 1회차 두 소스 기준점 저장 → 최신 ID를 빼고 2회차 새 글 1건씩 큐 적재(아파트너는 상세 시각 반영) → 3회차 새 글 0건, 큐 중복 없음. 시험 데이터는 삭제(배포 시 기준점 새로 잡음)
- 이슈/결정:
  - (승인) `CollectorPort.fetch_recent_posts(known_ids)`로 변경, UseCase는 상태를 먼저 조회. 상태 조회 실패 시 수집하지 않음
  - (결정) 아파트너는 매 실행 로그인으로 시작, 안정화 단계에서 차단 징후가 보이면 세션 재사용으로 전환
  - 방해 금지 시간 누락 위험: 네이버는 50건으로 완화, 아파트너는 목록 10건 그대로 (민원 글 빈도가 낮아 우선 유지)
  - 네이버 쿠키가 만료되어 요약이 비어 옴 (어제 15/15 → 오늘 0/5). 제목만으로 동작하며, 만료 감지 알림은 8단계에서 검토
  - `.env`의 `NAVER_CAFE_ID`가 숫자 ID가 아니어서 `24780932`로 수정, `APARTNER_BASE_URL` 추가
  - 의존성 `beautifulsoup4` 추가
- 다음: 7단계 메신저봇R 스크립트 (공기계 필요) 또는 8단계 관리자 알림 (공기계 없이 가능)

## 2026-12-01 (8단계)
- 완료:
  - 8단계 관리자 알림 — 단위 테스트 누적 271건 통과
    - Domain `alerting.py`: 문제 키 `{범위}/{세부}`, 첫 발생 즉시 알림 → 6시간 동안 횟수만 누적 → 이후 "장애 지속 (N회째)", 점검한 범위에서 사라지면 "복구됨" 1회
    - `ReportHealth` UseCase: 수집 결과(실패 소스·수집기 경고) + 봇 상태(heartbeat 30분 끊김, 30분 넘은 PENDING)를 문제로 바꿔 알림. 기록은 발송 성공 후에만 저장
    - 네이버 쿠키 만료 감지: 최근 글 3건 이상이 모두 요약 없음 → `naver_cafe/warn:cookie_expired`
    - 카카오 "나에게 보내기": `KakaoApi`(200자 제한), 토큰 자동 갱신(만료 5분 전·401 시 1회), `KakaoAdminAlert`, `kakao_memo` 대상 발송기(큐 행으로 중복 방지)
    - 마이그레이션 0002 `kakao_token`(service_role 전용) 적용, `python -m src.entrypoints.kakao_login`으로 최초 동의·토큰 저장
    - Supabase 클라이언트: 타임아웃 30초, 조회(GET)만 네트워크 오류 시 최대 3회 시도
  - 실제 확인 (운영 Supabase + 카카오톡): 아파트너 비밀번호를 일부러 틀림 → 1회차 알림 1회, 2회차 억제, 복구 → "복구됨" 1회. 테스트 행 삭제(카카오 토큰만 유지)
- 이슈/결정:
  - (승인) `CollectAndDispatch`에서 관리자 알림 제거, 결과에 오류 키·수집기 경고만 담음. 알림은 `ReportHealth`가 담당
  - (결정) 관리자 알림 채널은 카카오톡 "나에게 보내기" 고정, 발송 실패 시 종료 코드 1 → Actions 실패 메일이 예비 채널
  - 카카오 토큰은 환경변수가 아닌 Supabase에 저장 (리프레시 토큰이 갱신되면 저장소에 다시 써야 하므로)
  - Supabase(시드니, 무료) 응답이 간헐적으로 2~15초 → 15초 타임아웃에 걸려 위 클라이언트 수정 (승인). 쓰기는 중복 위험 때문에 재시도하지 않음
  - 카카오 앱 설정에서 "카카오 로그인 활성화"를 빠뜨리면 KOE004
  - 카카오 텍스트 200자 제한으로 긴 글 알림은 잘림(링크 포함). 링크 도메인 미등록이면 버튼 없이 발송
- 다음: 9단계 GitHub Actions 배포 (Secrets에 카카오 키 포함) 또는 7단계 메신저봇R

## 2026-12-01 (새 글 알림을 나에게 보내기로)
- 완료:
  - 카카오 200자 초과 메시지를 줄 단위로 나눠 발송 (글 주소 줄은 잘리지 않음) — `e8705d3`
  - 네이버 알림 링크를 공유 링크 형식(`cafe.naver.com/{영문이름}/{글번호}`)으로 변경, 선택 환경변수 `NAVER_CAFE_URL_NAME` — 단위 테스트 누적 282건 통과
  - 로컬 `config/routing_rules.json`(커밋 안 함): 네이버(공지 제외)·아파트너 전체 → `kakao_memo`, 23:00~07:00 보류
  - 실제 확인: 네이버·아파트너 최신 글 1건씩 카카오톡 수신, 아파트너 226자 → 2개 메시지, 네이버 링크는 휴대폰에서 로그인 후 정상 열림
- 이슈/결정:
  - (결정) 새 글 알림은 우선 카카오톡 "나에게 보내기"로 완성·배포하고, 메신저봇R(단톡방)은 이후 설정만 바꿔 전환
  - 카카오톡 인앱 브라우저는 PC 웹 주소 `cafe.naver.com/ca-fe/cafes/{숫자ID}/articles/{글}`를 열지 못함. 카페 영문 이름은 목록 API 응답에 없어 환경변수로 받음
  - 카페가 회원 전용이라 처음 한 번은 네이버 로그인 필요
- 다음: 9단계 GitHub Actions 배포 (Secrets에 `NAVER_CAFE_URL_NAME`, 카카오 키, `ROUTING_RULES_JSON` 포함)

## 2026-12-01 (9단계)
- 완료:
  - `.github/workflows/collect.yml`: cron `*/10`(UTC) + 수동 실행, `concurrency: collect`, `contents: read`, 10분 제한, 의존성만 설치 후 체크아웃 위치에서 실행 — `f79b5b7`
  - (승인) 종료 코드 정책 변경: 소스 실패가 카카오 관리자 알림으로 전달되면 0, 관리자 알림 발송 실패 또는 카카오 미설정 상태의 소스 실패만 1 — 단위 테스트 누적 284건
  - Secrets 등록: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `NAVER_CAFE_ID`, `NAVER_MENU_ID`, `NAVER_CAFE_URL_NAME`, `APARTNER_BASE_URL`, `KAKAO_REST_API_KEY`, `KAKAO_CLIENT_SECRET`, `ROUTING_RULES_JSON` (+ 기존 `APARTNER_ID`, `APARTNER_PASSWD`)
  - Actions 수동 실행: 1회차 두 소스 기준점 저장, 2회차 새 글 0건 정상 종료 (해외 IP에서 네이버·아파트너 모두 정상)
- 진행 중:
  - 완료 조건 확인: 예약 실행으로 실제 새 글 알림이 카카오톡에 도착 (새 글이 올라오기를 기다리는 중)
- 이슈/결정:
  - `pyproject.toml`에 빌드 설정이 없어 `pip install .` 대신 의존성 목록만 추출해 설치
  - 네이버 쿠키 Secret은 등록하지 않음 (만료 상태, 제목만 수신)
  - `probe.yml`·`PROBE_COOKIE`는 사용자 결정으로 당분간 유지
  - 이제 Supabase 상태가 운영 상태다. 로컬 실제 실행도 같은 상태를 공유하므로, 로컬에서 실제 실행하거나 상태·큐를 지우지 않는다 (지우면 다음 실행이 기준점을 다시 잡아 그 사이 글을 놓침)
- 다음: 예약 실행 알림 수신 확인 후 9단계 완료 처리, 10단계 안정화(지연·누락 관찰, 운영 가이드)

## 2026-12-01 (알림 내용 결정)
- 완료:
  - `kakao_memo` 대상 메시지를 200자 안에 맞춤: 제목·작성자·시각·주소는 그대로, 요약만 남는 길이로 줄임(10자 미만이면 생략) — 글 1건 = 메시지 1개. 단톡방 대상은 요약 100자 유지 — 단위 테스트 누적 289건
  - 실제 아파트너 글 5건 확인: 226·202·219자 → 200자, 요약·주소 유지
- 이슈/결정:
  - (결정) 네이버는 쿠키를 넣지 않고 제목만 받는다. 자동 쿠키 갱신은 네이버 자동 로그인(해외 IP 차단·보호조치·약관) 위험 때문에 하지 않음
  - (결정) 아파트너는 짧은 요약 포함 (링크가 있으므로 내용은 맛보기만)
  - 아파트너는 매 실행 로그인이라 쿠키 만료 문제 없음. 하루 최대 144회 로그인으로 차단되면 세션 재사용으로 전환
  - 예약 실행이 등록 후 2시간 넘게 0회 → 저녁까지 관찰, 계속 없으면 외부 예약 서비스(cron-job.org → workflow_dispatch) 검토

## 2026-12-01 (9단계 완료)
- 완료:
  - 9단계 완료 조건 충족: cron-job.org → `workflow_dispatch` 실행에서 네이버 새 글 1건을 찾아 카카오톡 발송 (16:52)
  - cron-job.org 작업: 10분마다 `POST https://api.github.com/repos/elkain82-cmd/minwon-alimi/actions/workflows/collect.yml/dispatches`, 본문 `{"ref":"main"}`, 헤더 `Authorization: Bearer <토큰>`, `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`, `Content-Type: application/json`, `User-Agent`. 성공 응답은 204
  - GitHub 토큰: fine-grained `minwon-alimi-cron`, 저장소 `minwon-alimi`만, 권한 Actions 읽기·쓰기 + Metadata 읽기 (만료 없음)
- 이슈/결정:
  - GitHub `schedule`이 등록 후 5시간 넘게 한 번도 실행되지 않음 (워크플로우 끄고 켜기도 효과 없음, GitHub 상태 정상). 외부 예약으로 대체하고 `schedule`은 예비로 유지 (`concurrency`로 겹침 방지)
  - 토큰에 처음 Contents 쓰기 권한이 잘못 들어가 403 → Actions 읽기·쓰기로 수정 (코드 쓰기 권한은 제거)
  - 토큰이 만료 없음이라 유출 시 직접 삭제해야 함. 10단계 운영 가이드에 교체 절차 기록
- 다음: 10단계 안정화 (1주간 지연·누락 관찰, 운영 가이드: 토큰 교체, 카카오 재연결, 예약 재활성화, 장애 대응)

## 2026-12-01 (7단계 선작성)
- 완료:
  - `bot/messenger_bot_r.js`: 2분마다 heartbeat → `claim_notifications`(5건) → `bot.send` → `complete_notification`. 메시지 사이 1.5초 간격, 보고 실패 시 1회 재시도, 재컴파일 시 이전 스레드 중지, publishable 키만 허용
  - Node 단위 테스트 35건 (`node --test bot/test`, 의존성 없음, Rhino 비호환 문법 검사 포함)
  - RPC 실연동 테스트 3건 (`tests/integration/test_bot_rpc_live.py`): publishable 키 + apikey 헤더로 선점·성공·실패 보고·heartbeat 확인, 큐 직접 조회 차단 확인. 테스트 행은 삭제됨
  - 설치 안내 `bot/README.md`
- 진행 중:
  - 기기 확보 대기 (공기계 또는 듀얼 메신저, 봇 전용 카카오 계정)
- 이슈/결정:
  - 반복 실행은 `TICK` 이벤트(20ms, 최신 알파만 완전 지원) 대신 `java.lang.Thread` + `startCompile` 중지
  - publishable 키는 JWT가 아니므로 `Authorization` 없이 `apikey` 헤더만 보냄 (Python 클라이언트와 동일)
  - 방 세션이 없으면(재부팅 후 대상 방에 메시지가 오기 전) 발송 실패로 보고되고, 3회(약 6분) 뒤 FAILED가 됨 — 실기기 확인 후 개선 여부 결정
- 다음: 기기 설치 → 실제 단톡방 발송 확인 → `ROUTING_RULES_JSON`에 `messenger_bot_r` 대상 추가

## 2026-12-09 (7단계 완료: 단톡방 발송)
- 완료:
  - 공기계(SM-G781N, Android 13) 설치: 메신저봇R 0.7.39a(GitHub) + 카카오톡 25.5.1, 봇 `minwon_alimi`(`DEVICE_ID` phone-1) 실행, heartbeat 2분 주기 확인
  - 실제 단톡방 확인: 메신저봇이 방 이름 "논현센트럴뷰 4기"·단톡방 여부를 정상으로 읽고 `bot.send` 3회 성공(리스너·백그라운드 스레드). 큐에 넣은 시험 알림 1건 → 봇이 선점·발송·SENT 보고(10:35)
  - 라우팅 전환: 네이버(공지 제외)·아파트너 전체 → `messenger_bot_r` 대상 `apt_group`(단톡방만). 로컬 `config/routing_rules.json`(커밋 안 함)과 Secret `ROUTING_RULES_JSON` 갱신, 10:40 Actions 실행 정상
  - `bot/README.md`: 버전 조합·카카오톡 설치 방법·자동 업데이트 끄기·증상별 확인 항목·실기기 확인 결과 추가
  - 시험 정리: 큐 시험 행(id 17·18·19·21) 삭제, 진단·시험용 봇과 임시 파일 삭제
- 이슈/결정:
  - Play 스토어 메신저봇R 0.7.29a는 카카오톡 26.x 알림에서 단톡방 이름 대신 보낸 사람 이름을 방 이름으로 읽음(`group=false`) → 방 이름이 맞지 않아 `room session missing`
  - GitHub 0.7.39a는 카카오톡 26.10.2 알림의 바로가기 ID(`방ID_숫자`)를 숫자로 읽다 `NumberFormatException`으로 앱 전체가 죽음. 끄는 설정 없음
  - (결정) 스크립트가 알림을 직접 분석하는 방식(설계 승인) 대신 카카오톡을 25.5.1로 낮춤 (설치된 카카오톡과 서명 SHA-256 일치 확인). 봇 코드는 수정하지 않음
  - 위험: 카카오톡이 자동 업데이트되면 메신저봇이 다시 죽음 → Play 스토어 자동 업데이트 끔(사용자). 최소 지원 버전이 25.5.1을 넘으면 직접 분석 방식으로 전환 필요
  - 공기계 화면 꺼짐 시간 10분 유지 (작업 중 adb 확인용)
- 다음: 10단계 안정화 — 화면 꺼짐 상태에서 봇 heartbeat 유지 관찰, 실제 새 글이 단톡방에 오는지 확인

## 2026-12-09 (10단계 시작)
- 완료: 첫 실제 단톡방 알림 — 10:50 수집에서 아파트너 새 글 1건 → 10:51 봇 발송 성공
- 진행 중: 10단계 안정화 (1주 관찰)
- 이슈/결정: 글 게시 후 단톡방 도착까지 최대 약 12분 (cron-job.org 10분 + 봇 폴링 2분)
- 다음: heartbeat 끊김·지연·누락 관찰, 운영 가이드(토큰 교체, 카카오 재연결, 예약 재활성화, 장애 대응) 작성

## 2026-12-15 (아파트너 사이트 개편 대응)
- 완료:
  - 원인: 12-09 14:00~14:10(KST) 아파트너 웹이 Next.js로 개편되어 `POST /v2/sign/in`이 307로 로그인 화면에 되돌려 보냄 → 로그 `apartner login failed (result=None)`. 계정·비밀번호 문제 아님
  - `ApartnerCollector` 수정 — 단위 테스트 누적 통과, 실제 연동 테스트(아파트너) 통과
    - 로그인: `/v2/login` 스크립트에서 서버 액션 `loginAction` ID 탐색 → `POST /v2/login`(`Next-Action` 헤더, React 폼 형식 `_1_id`·`_1_password`·`0=[{},"$K1"]`) → `hp_access_token` 쿠키로 성공 판단. 로그인 전 쿠키 초기화(로그인 상태면 로그인 화면이 홈으로 넘어감)
    - 목록: `/v2/boards/complaint`, 로딩용 빈 표는 건너뛰고 `td[data-column]`으로 읽음, 제목의 댓글 수 표시 제거. 글을 하나도 못 읽으면 구조 변경으로 보고 `BusinessError`
    - 상세: `/v2/boards/complaint/{id}`, `*_firstDate` 칸의 최초 작성 시각, 같은 접두사의 `*_body` 본문(댓글 본문 제외)
- 이슈/결정:
  - (결정) 수정 후 첫 실행에서 예전 기준점과 글 번호가 달라 목록 글이 한꺼번에 발송돼도 괜찮음 (사용자)
  - 12-09 이후 아파트너 수집이 모두 실패했지만, 현재 최신 글이 10-04라 놓친 새 글은 없음
  - Actions가 초록색이었던 이유: 소스 실패가 카카오 관리자 알림으로 전달되면 종료 코드 0. 빨간 실행(12-11, 12-12 2회)은 관리자 알림 발송 자체가 실패한 경우
  - 메신저봇 heartbeat가 12-09 오후(15:10~17:10 KST 사이)부터 끊김(`bot/heartbeat_stale`) — 별도 확인 필요
- 다음: 배포 후 Actions 로그에서 `apartner: ok` 확인, 공기계 봇 상태 확인

## 2026-12-16 (텔레그램 발송 추가)
- 완료:
  - 배포 후 확인: 12-15 08:30 실행 `apartner: ok (new 0)` — 글 번호 체계가 이어져 대량 발송 없음
  - 네이버 "관리소 Q & A"(메뉴 94) 새 글은 12-14 17:00 수집·큐 적재(`new 1, sent 1`)됐으나 공기계 봇이 멈춰 단톡방 미도착
  - 텔레그램 대상 `type: telegram`(`chat_id` 숫자 또는 `@공개채널`) 추가 — 단위 테스트 전체 통과
    - `infrastructure/telegram/api.py`: `sendMessage`(4096자 줄 단위 분할, 링크 미리보기 끔), 오류 메시지에서 봇 토큰 제거
    - (승인) 직접 발송기의 중복 방지(큐 행 PROCESSING → SENT/FAILED)를 `supabase/recorded_notifier.py` `RecordedNotifier`로 분리, 카카오 `KakaoMemoNotifier`는 `memo_delivery`로 대체
    - `python -m src.entrypoints.telegram_chat_id`: 봇이 최근 본 대화방 chat_id 출력
    - 마이그레이션 0003 적용(Session pooler): `notification_queue.target_type`에 `telegram` 허용
    - `collect.yml`에 Secret `TELEGRAM_BOT_TOKEN` 전달, 예시 설정·스키마·`.env.example` 갱신
  - 텔레그램 운영 연결(16:46): 봇 생성·그룹 초대(사용자), 일반 그룹 chat_id 확인 후 시험 메시지 발송 성공, Secret `TELEGRAM_BOT_TOKEN` 등록, `ROUTING_RULES_JSON`에 `apt_telegram` 추가(네이버·아파트너 → 단톡방 + 텔레그램), 수동 실행 정상 종료
- 진행 중: 실제 새 글의 텔레그램 도착 확인
- 이슈/결정(텔레그램):
  - 일반 그룹이라 슈퍼그룹으로 전환되면 chat_id가 `-100…`으로 바뀌어 발송 실패 → `telegram_chat_id`로 다시 확인해 Secret 갱신
- 이슈/결정:
  - 한 소스의 알림 중 하나라도 발송에 실패하면 그 실행에서 나머지 알림도 보내지 않고 다음 실행에서 전체 재시도한다(기존 UseCase 동작). 텔레그램 설정이 틀리면 단톡방 큐 적재도 함께 막힐 수 있음 → 대상별 실패 격리 검토 필요
- 다음: 텔레그램 실제 발송 확인, 대상별 실패 격리 여부 결정, 공기계 봇 복구

## 2026-12-17 (관리자 알림 간격 조정)
- 완료: 장애 지속 알림 간격 6시간 → 12시간 (`DEFAULT_REMINDER_INTERVAL`). 첫 발생 즉시 1회, 복구 시 1회는 그대로
- 완료: 텔레그램 실제 새 글 도착 확인(사용자), 12-14 네이버 15972번 글(단톡방 큐 대기)을 텔레그램으로 수동 발송
- 이슈/결정: 공기계 메신저봇R 앱이 실행되지 않음(사용자 확인). 단톡방 대상은 라우팅에 유지, 봇 알림은 12시간마다 옴
- 다음: 공기계 복구 또는 단톡방 대상 제외 결정, 대상별 실패 격리 검토
