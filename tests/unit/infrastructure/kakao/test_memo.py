from datetime import UTC, datetime, timedelta

import pytest

from src.domain.errors import ExternalSystemError
from src.domain.notification import Notification
from src.domain.routing_config import Target
from src.infrastructure.kakao.api import KakaoApi, KakaoUnauthorizedError, TokenSet
from src.infrastructure.kakao.memo import (
    KakaoAdminAlert,
    KakaoMemoNotifier,
    KakaoMemoSender,
    KakaoTokenStore,
)
from src.infrastructure.supabase.rest_client import SupabaseRestClient

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
VALID = TokenSet("acc", NOW + timedelta(hours=5), "ref", NOW + timedelta(days=50))


@pytest.fixture
def api(mocker):
    return mocker.Mock(spec=KakaoApi)


@pytest.fixture
def store(mocker):
    s = mocker.Mock(spec=KakaoTokenStore)
    s.load.return_value = VALID
    return s


@pytest.fixture
def sender(api, store):
    return KakaoMemoSender(api, store, clock=lambda: NOW)


class TestSender:
    def test_sends_with_stored_token(self, sender, api, store):
        sender.send("hello")

        api.send_memo.assert_called_once_with("acc", "hello", link_url=None)
        api.refresh.assert_not_called()
        store.save.assert_not_called()

    def test_refreshes_token_close_to_expiry(self, sender, api, store):
        store.load.return_value = TokenSet("old", NOW + timedelta(minutes=2), "ref", None)
        api.refresh.return_value = TokenSet("new", NOW + timedelta(hours=6), None, None)

        sender.send("hello")

        api.refresh.assert_called_once_with("ref")
        saved = store.save.call_args.args[0]
        # 응답에 새 리프레시 토큰이 없으면 기존 것을 계속 쓴다
        assert (saved.access_token, saved.refresh_token) == ("new", "ref")
        api.send_memo.assert_called_once_with("new", "hello", link_url=None)

    def test_rotated_refresh_token_is_saved(self, sender, api, store):
        store.load.return_value = TokenSet("old", NOW - timedelta(minutes=1), "ref", None)
        api.refresh.return_value = TokenSet(
            "new", NOW + timedelta(hours=6), "ref2", NOW + timedelta(days=60)
        )

        sender.send("hello")

        saved = store.save.call_args.args[0]
        assert saved.refresh_token == "ref2"
        assert saved.refresh_expires_at == NOW + timedelta(days=60)

    def test_unauthorized_triggers_one_refresh_and_retry(self, sender, api, store):
        api.send_memo.side_effect = [KakaoUnauthorizedError("expired"), None]
        api.refresh.return_value = TokenSet("new", NOW + timedelta(hours=6), None, None)

        sender.send("hello")

        assert api.send_memo.call_count == 2
        assert api.send_memo.call_args.args[0] == "new"

    def test_second_unauthorized_propagates(self, sender, api):
        api.send_memo.side_effect = KakaoUnauthorizedError("expired")
        api.refresh.return_value = TokenSet("new", NOW + timedelta(hours=6), None, None)

        with pytest.raises(ExternalSystemError):
            sender.send("hello")

    def test_not_logged_in_is_external_error(self, sender, store):
        store.load.return_value = None

        with pytest.raises(ExternalSystemError, match="kakao_login"):
            sender.send("hello")

    def test_long_text_is_sent_as_multiple_messages_in_order(self, sender, api, store):
        url = "https://cafe.naver.com/ca-fe/cafes/1/articles/2"

        sender.send("제목\n" + "요" * 190 + "\n" + url)

        texts = [c.args[1] for c in api.send_memo.call_args_list]
        assert texts == ["제목\n" + "요" * 190, url]
        store.load.assert_called_once()

    def test_token_refreshed_mid_split_is_reused_for_rest(self, sender, api, store):
        api.send_memo.side_effect = [None, KakaoUnauthorizedError("expired"), None, None]
        api.refresh.return_value = TokenSet("new", NOW + timedelta(hours=6), None, None)

        sender.send("\n".join(["a" * 150, "b" * 150, "c" * 150]))

        tokens = [c.args[0] for c in api.send_memo.call_args_list]
        assert tokens == ["acc", "acc", "new", "new"]
        api.refresh.assert_called_once()


def test_admin_alert_sends_message(mocker):
    sender = mocker.Mock(spec=KakaoMemoSender)

    KakaoAdminAlert(sender).alert("장애", key="bot/heartbeat_stale")

    sender.send.assert_called_once_with("장애")


class TestNotifier:
    @pytest.fixture
    def rest(self, mocker):
        return mocker.Mock(spec=SupabaseRestClient)

    @pytest.fixture
    def memo_sender(self, mocker):
        return mocker.Mock(spec=KakaoMemoSender)

    @pytest.fixture
    def notification(self):
        return Notification(
            target=Target("admin_me", "kakao_memo", {}),
            text="[네이버카페] 주차 문의",
            dedup_key="naver_cafe:1:admin_me",
            post_identities=(("naver_cafe", "1"),),
        )

    def notifier(self, memo_sender, rest):
        return KakaoMemoNotifier(memo_sender, rest, clock=lambda: NOW)

    def test_new_notification_is_recorded_sent_and_marked(self, memo_sender, rest, notification):
        rest.insert.return_value = [{"id": 7}]

        self.notifier(memo_sender, rest).send(notification)

        row = rest.insert.call_args.args[1][0]
        assert row["dedup_key"] == "naver_cafe:1:admin_me"
        assert row["target_type"] == "kakao_memo"
        assert row["status"] == "PROCESSING"
        assert rest.insert.call_args.kwargs == {"on_conflict": "dedup_key"}
        memo_sender.send.assert_called_once_with("[네이버카페] 주차 문의")
        filters, values = rest.update.call_args.args[1:]
        assert filters == {"dedup_key": "eq.naver_cafe:1:admin_me"}
        assert values["status"] == "SENT"
        assert values["sent_at"] == NOW.isoformat()

    def test_already_sent_is_skipped(self, memo_sender, rest, notification):
        rest.insert.return_value = []
        rest.select.return_value = [{"status": "SENT"}]

        self.notifier(memo_sender, rest).send(notification)

        memo_sender.send.assert_not_called()
        rest.update.assert_not_called()

    def test_previously_failed_is_retried(self, memo_sender, rest, notification):
        rest.insert.return_value = []
        rest.select.return_value = [{"status": "FAILED"}]

        self.notifier(memo_sender, rest).send(notification)

        memo_sender.send.assert_called_once()
        assert rest.update.call_args.args[2]["status"] == "SENT"

    def test_send_failure_is_recorded_and_raised(self, memo_sender, rest, notification):
        rest.insert.return_value = [{"id": 7}]
        memo_sender.send.side_effect = ExternalSystemError("kakao down")

        with pytest.raises(ExternalSystemError):
            self.notifier(memo_sender, rest).send(notification)

        values = rest.update.call_args.args[2]
        assert values["status"] == "FAILED"
        assert "kakao down" in values["last_error"]
