import pytest

from src.domain.errors import ExternalSystemError
from src.domain.notification import Notification
from src.domain.routing_config import Target
from src.infrastructure.supabase.queue_notifier import SupabaseQueueNotifier
from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.infrastructure.supabase.state_repository import SupabaseStateRepository


@pytest.fixture
def rest(mocker):
    return mocker.Mock(spec=SupabaseRestClient)


class TestSupabaseStateRepository:
    def test_returns_none_when_source_never_saved(self, rest):
        rest.select.return_value = []

        assert SupabaseStateRepository(rest).get_seen_ids("naver_cafe") is None
        rest.select.assert_called_once_with(
            "collector_state", {"source": "eq.naver_cafe", "select": "seen_ids"}
        )

    def test_returns_saved_ids_in_order(self, rest):
        rest.select.return_value = [{"seen_ids": ["3", "2", "1"]}]

        assert SupabaseStateRepository(rest).get_seen_ids("naver_cafe") == ["3", "2", "1"]

    def test_saved_empty_list_is_not_none(self, rest):
        rest.select.return_value = [{"seen_ids": []}]

        assert SupabaseStateRepository(rest).get_seen_ids("naver_cafe") == []

    def test_save_upserts_by_source(self, rest):
        SupabaseStateRepository(rest).save_seen_ids("apartner", ["9", "8"])

        table, rows = rest.upsert.call_args.args
        assert table == "collector_state"
        assert rows[0]["source"] == "apartner"
        assert rows[0]["seen_ids"] == ["9", "8"]
        assert "updated_at" in rows[0]
        assert rest.upsert.call_args.kwargs == {"on_conflict": "source"}

    def test_propagates_external_errors(self, rest):
        rest.select.side_effect = ExternalSystemError("down")

        with pytest.raises(ExternalSystemError):
            SupabaseStateRepository(rest).get_seen_ids("naver_cafe")


class TestSupabaseQueueNotifier:
    def notification(self, target: Target) -> Notification:
        return Notification(
            target=target,
            text="[네이버카페] 제목",
            dedup_key="naver_cafe:1:apt_group",
            post_identities=(("naver_cafe", "1"),),
        )

    def test_enqueues_pending_row_ignoring_duplicates(self, rest):
        target = Target("apt_group", "messenger_bot_r", {"room": "민원방"})

        SupabaseQueueNotifier(rest).send(self.notification(target))

        table, rows = rest.upsert.call_args.args
        assert table == "notification_queue"
        assert rows == [
            {
                "dedup_key": "naver_cafe:1:apt_group",
                "target_id": "apt_group",
                "target_type": "messenger_bot_r",
                "room": "민원방",
                "message": "[네이버카페] 제목",
            }
        ]
        assert rest.upsert.call_args.kwargs == {
            "on_conflict": "dedup_key",
            "ignore_duplicates": True,
        }

    def test_room_is_none_for_targets_without_room(self, rest):
        target = Target("admin_me", "kakao_memo", {})

        SupabaseQueueNotifier(rest).send(self.notification(target))

        assert rest.upsert.call_args.args[1][0]["room"] is None

    def test_propagates_external_errors(self, rest):
        rest.upsert.side_effect = ExternalSystemError("down")
        target = Target("apt_group", "messenger_bot_r", {"room": "민원방"})

        with pytest.raises(ExternalSystemError):
            SupabaseQueueNotifier(rest).send(self.notification(target))
