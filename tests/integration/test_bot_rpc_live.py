"""공기계 봇(bot/messenger_bot_r.js)이 쓰는 RPC를 같은 방식으로 호출한다.

봇과 똑같이 publishable 키를 apikey 헤더로만 보낸다.

$env:MINWON_LIVE_TESTS = "1"; .\\.venv\\Scripts\\python -m pytest tests/integration
"""

import os
import uuid
from pathlib import Path

import httpx
import pytest

from src.infrastructure.config.env import load_dotenv
from src.infrastructure.supabase.rest_client import SupabaseRestClient

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MINWON_LIVE_TESTS") != "1", reason="live tests disabled"),
]

BOT_USER_AGENT = "minwon-alimi-bot/1.0"


@pytest.fixture(scope="module")
def env():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    return os.environ


@pytest.fixture(scope="module")
def rest(env):
    with SupabaseRestClient(env["SUPABASE_URL"], env["SUPABASE_SERVICE_ROLE_KEY"]) as client:
        yield client


@pytest.fixture(scope="module")
def bot_rpc(env):
    base = env["SUPABASE_URL"].rstrip("/") + "/rest/v1/rpc/"
    headers = {
        "apikey": env["SUPABASE_ANON_KEY"],
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
        "User-Agent": BOT_USER_AGENT,
    }
    with httpx.Client(headers=headers, timeout=30.0) as client:

        def call(name, args):
            return client.post(base + name, json=args)

        yield call


@pytest.fixture
def run_id():
    return f"livetest-{uuid.uuid4().hex[:8]}"


def _pending_bot_rows(rest):
    return rest.select(
        "notification_queue",
        {"target_type": "eq.messenger_bot_r", "status": "eq.PENDING", "select": "id"},
    )


def test_claim_send_complete_round_trip(rest, bot_rpc, run_id):
    # claim은 대기 중인 봇 행을 모두 가져가므로 실제 운영 행이 있으면 건드리지 않는다
    if _pending_bot_rows(rest):
        pytest.skip("real messenger_bot_r rows are pending")

    keys = [f"{run_id}:ok", f"{run_id}:fail"]
    try:
        for key in keys:
            rest.insert(
                "notification_queue",
                [
                    {
                        "dedup_key": key,
                        "target_id": "livetest",
                        "target_type": "messenger_bot_r",
                        "room": "테스트방",
                        "message": "봇 RPC 통합 테스트",
                    }
                ],
                on_conflict="dedup_key",
            )

        claimed = bot_rpc("claim_notifications", {"p_limit": 5})
        assert claimed.status_code == 200
        rows = claimed.json()
        assert {r["room"] for r in rows} == {"테스트방"}
        assert len(rows) == 2
        ok_id, fail_id = sorted(r["id"] for r in rows)

        assert bot_rpc(
            "complete_notification", {"p_id": ok_id, "p_success": True, "p_error": None}
        ).is_success
        assert bot_rpc(
            "complete_notification",
            {"p_id": fail_id, "p_success": False, "p_error": "room session missing"},
        ).is_success

        state = {
            r["id"]: r
            for r in rest.select(
                "notification_queue",
                {
                    "dedup_key": f"in.({','.join(keys)})",
                    "select": "id,status,retry_count,last_error",
                },
            )
        }
        assert state[ok_id]["status"] == "SENT"
        assert state[fail_id] == {
            "id": fail_id,
            "status": "PENDING",
            "retry_count": 1,
            "last_error": "room session missing",
        }
    finally:
        rest.delete("notification_queue", {"dedup_key": f"in.({','.join(keys)})"})


def test_heartbeat_upserts(rest, bot_rpc, run_id):
    try:
        for _ in range(2):
            res = bot_rpc("record_heartbeat", {"p_device_id": run_id, "p_app_info": BOT_USER_AGENT})
            assert res.is_success
        rows = rest.select("bot_heartbeat", {"device_id": f"eq.{run_id}", "select": "app_info"})
        assert rows == [{"app_info": BOT_USER_AGENT}]
    finally:
        # 남겨두면 수집기가 30분 뒤 "메신저봇 응답 없음" 알림을 보낸다
        rest.delete("bot_heartbeat", {"device_id": f"eq.{run_id}"})


def test_publishable_key_cannot_read_queue_directly(env):
    res = httpx.get(
        env["SUPABASE_URL"].rstrip("/") + "/rest/v1/notification_queue",
        params={"select": "id", "limit": "1"},
        headers={"apikey": env["SUPABASE_ANON_KEY"], "User-Agent": BOT_USER_AGENT},
        timeout=30.0,
    )
    # RLS 정책이 없으므로 권한 오류이거나 빈 결과여야 한다
    assert res.status_code in (401, 403) or res.json() == []
