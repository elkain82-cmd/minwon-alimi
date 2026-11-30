"""실제 Supabase에 붙는 통합 테스트. MINWON_LIVE_TESTS=1 일 때만 실행한다.

$env:MINWON_LIVE_TESTS = "1"; .\\.venv\\Scripts\\python -m pytest tests/integration
"""

import os
import uuid
from pathlib import Path

import pytest

from src.domain.notification import Notification
from src.domain.routing_config import Target
from src.infrastructure.config.env import load_dotenv
from src.infrastructure.supabase.queue_notifier import SupabaseQueueNotifier
from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.infrastructure.supabase.state_repository import SupabaseStateRepository

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MINWON_LIVE_TESTS") != "1", reason="live tests disabled"),
]


@pytest.fixture(scope="module")
def rest():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    with SupabaseRestClient(
        os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    ) as client:
        yield client


@pytest.fixture
def run_id():
    return f"livetest-{uuid.uuid4().hex[:8]}"


def test_state_round_trip(rest, run_id):
    repo = SupabaseStateRepository(rest)
    try:
        assert repo.get_seen_ids(run_id) is None
        repo.save_seen_ids(run_id, ["3", "2"])
        repo.save_seen_ids(run_id, ["4", "3", "2"])
        assert repo.get_seen_ids(run_id) == ["4", "3", "2"]
    finally:
        rest.delete("collector_state", {"source": f"eq.{run_id}"})


def test_queue_ignores_duplicate_dedup_key(rest, run_id):
    notifier = SupabaseQueueNotifier(rest)
    notification = Notification(
        target=Target("apt_group", "messenger_bot_r", {"room": "테스트방"}),
        text="통합 테스트 메시지",
        dedup_key=f"{run_id}:1:apt_group",
        post_identities=((run_id, "1"),),
    )
    try:
        notifier.send(notification)
        notifier.send(notification)

        rows = rest.select(
            "notification_queue",
            {"dedup_key": f"eq.{notification.dedup_key}", "select": "status,room,message"},
        )
        assert rows == [{"status": "PENDING", "room": "테스트방", "message": "통합 테스트 메시지"}]
    finally:
        rest.delete("notification_queue", {"dedup_key": f"eq.{notification.dedup_key}"})
