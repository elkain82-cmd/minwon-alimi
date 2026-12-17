# PLAN.md - 민원알리미 진행 계획

진행 원칙
- 위험한 것부터 확인한다: 비공식 연동(네이버, 아파트너, 메신저봇R)이 실제로 되는지 0단계에서 먼저 검증한다.
- 외부 연동 없이 끝낼 수 있는 부분(Domain, UseCase)을 먼저 TDD로 완성하고, 연동은 그 뒤에 어댑터로 붙인다.
- 각 단계는 "완료 조건"을 만족해야 다음 단계로 넘어간다. 단계 시작 전 설계 확인, 종료 후 STATE.md와 노션 작업 DB를 갱신한다.

## 0단계. 사전 검증 (사용자 작업 포함)
| # | 작업 | 담당 | 완료 조건 |
|---|---|---|---|
| 0-1 | GitHub public 저장소 생성 | 사용자 | 저장소 URL 확보 |
| 0-2 | Supabase 프로젝트 생성 | 사용자 | URL, anon 키, service_role 키 확보 |
| 0-3 | 네이버 카페 글 목록 API 확인 | 사용자 + 에이전트 | 개발자도구에서 목록 API URL 확인, 로컬과 GitHub Actions(해외 IP) 양쪽에서 쿠키로 호출 성공 |
| 0-4 | 아파트너 게시판 API·토큰 확인 | 사용자 + 에이전트 | 목록 API URL과 토큰 획득 방법, 토큰 유효기간 파악 |
| 0-5 | 공기계 메신저봇R 동작 확인 | 사용자 | 테스트 스크립트로 지정 단톡방에 메시지 발송 성공 |

> 0-3이 GitHub Actions에서 막히면 수집 실행 위치를 다시 정해야 하므로, 1단계 이후 작업보다 먼저 확인한다.

## 1단계. 프로젝트 골격
- `pyproject.toml`, pytest/respx/ruff 설정, `AGENTS.md` 3-1 디렉터리 구조, `.gitignore`, `.env.example`
- 완료 조건: `pytest` 실행 시 빈 테스트 통과, lint 통과

## 2단계. Domain (TDD)
- `Post`, `RoutingRule` 매칭(키워드, 제외 키워드, 매칭 필드, `*` 소스), 메시지 포맷팅(100자 요약, KST 표시, 묶음 메시지)
- 완료 조건: 성공·실패·엣지 케이스 테스트 통과, 외부 라이브러리 의존 없음

## 3단계. 라우팅 설정
- `routing_rules.schema.json`, 로더, 검증 실패 시 `BusinessError`
- 완료 조건: 정상/잘못된 설정 파일 테스트 통과

## 4단계. Ports + UseCase + dry-run 실행
- Port 인터페이스, `CollectAndDispatch`(신규 판별, 첫 실행 부트스트랩, 소스별 실패 격리), fake 어댑터로 테스트
- `python -m src.entrypoints.run --dry-run`
- 완료 조건: fake 수집기로 dry-run 시 라우팅 결과가 출력됨 (외부 연동 없이 전체 흐름 동작)

## 5단계. Supabase 연동
- 테이블 SQL(`notification_queue`, `collector_state`, `bot_heartbeat`, `error_alert_log`), UNIQUE 제약, RLS 정책
- `SupabaseStateRepository`, `SupabaseQueueNotifier`
- 완료 조건: 로컬 실행으로 큐에 PENDING 적재, 같은 글 재실행 시 중복 적재 안 됨

## 6단계. Collector 구현
- `NaverCafeCollector`, `ApartnerCollector` (0단계에서 확인한 API 기준, 응답 샘플은 개인정보 제거 후 fixture로 저장)
- 401/403 → `ExternalSystemError`, 파싱 실패 → `BusinessError`
- 완료 조건: fixture 기반 테스트 통과, 로컬에서 실제 수집 → 큐 적재 확인

## 7단계. 메신저봇R 스크립트
- 큐 폴링, PENDING → PROCESSING 선점, 발송 후 SENT, 재시도·FAILED, 오래된 PROCESSING 복구, heartbeat 갱신
- 완료 조건: 큐에 넣은 메시지가 단톡방에 1회만 발송되고 SENT로 바뀜
- 상태: 완료 (2026-12-09). 메신저봇R 0.7.39a + 카카오톡 25.5.1 조합으로 큐 시험 알림이 단톡방에 1회 발송·SENT 확인, 라우팅을 단톡방으로 전환
- 위험: 카카오톡 자동 업데이트 시 메신저봇이 죽음(자동 업데이트 끔). 카카오톡 최소 지원 버전이 25.5.1을 넘으면 스크립트가 알림을 직접 분석하는 방식(설계 승인됨)으로 전환

## 8단계. 관리자 알림
- 에러 알림(12시간 중복 억제, 12-17에 6시간에서 변경), 복구 알림, heartbeat 끊김·PENDING 적체 감시
- 완료 조건: 쿠키를 일부러 망가뜨렸을 때 알림 1회, 복구 시 "복구됨" 1회
- 상태: 완료 (2026-12-01, 카카오톡 "나에게 보내기"로 실제 확인)

## 9단계. GitHub Actions 배포
- 워크플로우(cron `*/10`, `workflow_dispatch`, `concurrency`), Secrets 등록
  - Secrets 추가분: `KAKAO_REST_API_KEY`, `KAKAO_CLIENT_SECRET`, `NAVER_CAFE_ID`, `NAVER_MENU_ID`, `APARTNER_BASE_URL`, `ROUTING_RULES_JSON`
  - 장애가 계속될 때 매 실행 실패 메일이 오는 문제 검토 (종료 코드 정책) → 카카오 알림 전달 시 0으로 변경
- 상태: 완료 (2026-12-01). GitHub `schedule`이 실행되지 않아 cron-job.org가 10분마다 `workflow_dispatch`를 호출하는 방식으로 대체, 실제 새 글 알림 수신 확인
- 변경: 알림 대상은 우선 카카오톡 "나에게 보내기", 단톡방(메신저봇R)은 7단계 후 설정 전환
- 완료 조건: 예약 실행으로 실제 새 글 알림이 단톡방에 도착

## 10단계. 안정화 (1주)
- 지연·누락·쿠키 만료 주기 관찰, 운영 가이드 보완, 트러블슈팅 기록
- 공기계: 화면 꺼짐 상태에서 heartbeat 유지, 실제 새 글의 단톡방 도착, 카카오톡 버전 고정 유지 확인
  - 12-09 오후(15:10~17:10 KST 사이)부터 heartbeat 끊김 — 공기계·메신저봇R 상태 확인 필요
- 텔레그램 발송(12-16 코드 완료): 사용자 준비 후 실제 그룹 발송 확인. 대상별 실패 격리(한 대상 실패가 다른 대상 발송을 막지 않게) 검토
- 아파트너 사이트 개편 대응(12-15 완료) 후속: 사이트가 다시 바뀌면 `apartner loginAction not found`·`no posts`(BusinessError)로 알림이 오므로 같은 방식으로 구조 재확인
- 완료 조건: 1주간 누락 없이 동작, 운영 가이드로 쿠키 갱신 절차 재현 가능
