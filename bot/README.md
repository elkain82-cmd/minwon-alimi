# 메신저봇R 발송 봇 설치 안내

수집기(GitHub Actions)가 Supabase 큐에 넣은 알림을 공기계의 메신저봇R이 2분마다 가져가 카카오톡 단톡방에 보낸다.

```
Actions 수집기 → notification_queue (PENDING)
공기계 봇 → claim_notifications → 카카오톡 발송 → complete_notification
          → record_heartbeat (2분마다, 30분 끊기면 관리자 알림)
```

## 1. 준비물
- 안드로이드 폰(공기계 또는 본인 폰의 듀얼 메신저)과 봇 전용 카카오톡 계정
- 알림을 받을 단톡방에 봇 계정을 초대해 둔다
- Supabase **publishable 키**(`sb_publishable_...`): 대시보드 > Project Settings > API Keys
  - secret 키(`sb_secret_...`)는 절대 폰에 넣지 않는다. 스크립트가 거부한다.

## 2. 메신저봇R 설치·권한

### 버전 조합 (중요)
| 앱 | 버전 | 받는 곳 |
|---|---|---|
| 메신저봇R (앱 이름 "메신저봇", `com.xfl.msgbot`) | 0.7.39a | GitHub 릴리스 (Play 스토어판 0.7.29a는 서명이 달라 업데이트 불가, 지우고 설치) |
| 카카오톡 | 25.5.1 | APKMirror `.apkm` (설치된 카카오톡과 서명 SHA-256 일치 확인 후 설치) |

- Play 스토어 0.7.29a는 최신 카카오톡 알림 형식을 몰라 단톡방 이름 대신 **보낸 사람 이름**을 방 이름으로 읽는다 (`group=false`).
- 0.7.39a는 카카오톡 26.x 알림(바로가기 ID `방ID_숫자`)을 처리하다 `NumberFormatException`으로 **앱 전체가 죽는다**. 끄는 설정이 없다.
- 그래서 카카오톡을 25.5.1로 낮춘다. 이 조합에서 방 이름·단톡방 여부를 정상으로 읽고 발송된다 (2026-12-09 확인).
- **Play 스토어에서 카카오톡 "자동 업데이트 사용"을 끈다.** 업데이트되면 메신저봇이 다시 죽는다.
- 카카오톡 최소 지원 버전(현재 v11.0.0)이 25.5.1보다 높아지면 이 조합은 더 쓸 수 없다.

카카오톡 설치(PC에서 adb, 분할 APK):
```powershell
adb uninstall com.kakao.talk
adb install-multiple base.apk split_config.arm64_v8a.apk split_config.xxhdpi.apk split_config.ko.apk split_config.en.apk
```
지우면 로그아웃되므로 봇 계정으로 다시 로그인하고 대상 방에 계정이 있는지 확인한다.

### 권한
1. 메신저봇R 설치 후 **알림 접근 권한**을 허용한다 (카카오톡 알림을 읽어야 방에 보낼 수 있다).
2. 배터리 최적화에서 메신저봇R을 **제외**한다. 빠지지 않으면 화면이 꺼진 뒤 폴링이 멈춘다.
3. 카카오톡 알림이 켜져 있어야 한다 (대상 단톡방 알림 끄기 금지). 설정 → 알림 → 알림 표시 → 알림 내용은 "이름 + 메시지"로 둔다.

## 3. 스크립트 등록
1. 메신저봇R에서 새 봇을 만든다 (API2 방식). 이름 예: `minwon-alimi`
2. [`messenger_bot_r.js`](messenger_bot_r.js) 전체를 붙여 넣는다.
3. 맨 위 `CONFIG`만 채운다.
   - `SUPABASE_URL`: `https://xxxx.supabase.co`
   - `SUPABASE_ANON_KEY`: publishable 키
   - `DEVICE_ID`: 기기 구분 이름 (예: `phone-1`)
4. 컴파일 후 봇을 켠다. 로그에 `minwon-alimi-bot/1.0 started`가 보이면 정상이다.
   - `config invalid: ...`가 보이면 해당 항목을 고친다.
5. 대상 단톡방에 아무 메시지나 한 번 보낸다 (아래 "방 세션" 참고).

## 4. 라우팅 전환
GitHub Secret `ROUTING_RULES_JSON`에 메신저봇R 대상을 추가하고 규칙의 `targets`를 바꾼다.

```json
"targets": {
  "me": { "type": "kakao_memo" },
  "apt_group": { "type": "messenger_bot_r", "room": "카카오톡에 보이는 방 이름 그대로" }
}
```

- `room`은 카카오톡 알림에 표시되는 방 이름과 **정확히** 같아야 한다.
- 전환 직후 한 번은 `me`와 `apt_group`을 함께 두고 양쪽으로 오는지 확인한 뒤 `me`를 뺀다.

## 5. 동작 확인
- Supabase `bot_heartbeat` 테이블에 `DEVICE_ID` 행의 `last_seen_at`이 2분마다 갱신된다.
- 새 글이 올라오면 `notification_queue`의 해당 행이 `PENDING → PROCESSING → SENT`로 바뀐다.

## 6. 방 세션 (가장 흔한 실패 원인)
메신저봇R은 앱이 켜진 뒤 그 방에서 알림을 한 번 받아야 그 방에 보낼 수 있다.
폰 재부팅·앱 재시작 후에는 **대상 방에 메시지가 한 번 와야** 발송이 된다.

- 세션이 없으면 발송 실패로 보고되고 `last_error`에 `room session missing`이 남는다.
- 서버는 실패한 알림을 다시 대기로 돌리지만 **3번 실패하면 FAILED**로 확정한다 (2분 주기 기준 약 6분).

## 7. 문제 해결
| 증상 | 확인할 것 |
|---|---|
| 관리자 알림 "메신저봇 응답 없음" | 폰 전원·네트워크, 메신저봇R 실행 여부, 배터리 최적화 제외 |
| 로그 `HTTP 401` | `SUPABASE_ANON_KEY` 오타 또는 키 재발급 여부 |
| `room session missing` | 대상 방에 메시지 보내기, `room` 이름 일치 여부 |
| 방 이름 대신 보낸 사람 이름으로 잡힘 | 메신저봇R이 0.7.39a인지 (위 "버전 조합") |
| 카카오톡 알림마다 메신저봇이 재시작됨 (`GLOBAL_LOG.json`에 "앱 시작" 반복) | 카카오톡이 26.x로 업데이트됨 → 25.5.1로 다시 낮추기 |
| 같은 글이 두 번 옴 | 로그 `report failed` 여부 (보고 실패 시 10분 뒤 재발송될 수 있음) |

스크립트를 수정해 다시 컴파일하면 이전 폴링 스레드는 자동으로 멈춘다.

## 8. 개발
- 단위 테스트: `node --test bot/test` (Node 20+, 의존성 없음)
- RPC 실연동: `$env:MINWON_LIVE_TESTS = "1"; .\.venv\Scripts\python -m pytest tests/integration/test_bot_rpc_live.py`
- 스크립트는 Rhino 호환을 위해 ES5 문법만 쓴다 (`var`, `function`). 테스트가 화살표 함수·`let`·`const` 등을 검사한다.

## 실제 기기에서 확인한 점 (2026-12-09, SM-G781N, Android 13)
- 0.7.39a API2의 `bot.send(room, msg)`는 boolean을 돌려준다 (성공 시 `true`). 리스너 안과 백그라운드 스레드 모두 발송된다.
- 큐 → 봇 → 단톡방 발송 → SENT 보고까지 동작한다.

## 아직 확인할 점
- 백그라운드 `java.lang.Thread`가 화면 꺼짐 상태로 오래 있어도 2분 주기로 도는지 (heartbeat 끊김 알림으로 관찰)
- 듀얼 메신저(복제 카카오톡)의 알림을 메신저봇R이 읽고 보낼 수 있는지
