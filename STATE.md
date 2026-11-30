# STATE.md - 민원알리미 진행 상태

## 2026-11-30
- 완료:
  - 0-1 GitHub public 저장소, 0-2 Supabase 프로젝트 생성
  - 0-3 네이버 카페 목록 API 검증: 로컬·해외 IP 모두 비로그인 200(요약 없음), 쿠키 사용 시 요약 15/15
  - 1단계 프로젝트 골격 (pyproject, venv, 디렉터리, pytest/ruff)
  - 2단계 Domain: `Post`, `RoutingRule`/`route`, 메시지 포맷팅(KST, 100자 요약, 6건 이상 묶음) — 테스트 49건 통과
- 진행 중:
  - 0-4 아파트너: 로그인 `POST /v2/sign/in`(id, passwd) 확인, `.env`에 계정 입력 대기
  - 0-5 메신저봇R 단톡방 발송 테스트 (사용자)
- 이슈/결정:
  - 시스템 예외 이름을 `ExternalSystemError`로 변경 (내장 `SystemError` 충돌 회피)
  - KST는 `zoneinfo` 대신 고정 오프셋 사용 (Windows tzdata 의존성 회피, 한국은 서머타임 없음)
  - 알림 내용(제목만 / 요약 포함) 결정 대기 — Domain은 요약이 비어 있으면 줄을 생략하므로 어느 쪽이든 대응
  - 채팅에 노출된 네이버 쿠키는 0단계 종료 후 로그아웃으로 무효화, `PROBE_COOKIE` 시크릿·probe 워크플로우 삭제 예정
- 다음: 3단계 라우팅 설정(`routing_rules.json` 스키마, 로더, 검증)
