from datetime import UTC, datetime

from src.domain.notification import plan_notifications
from src.domain.routing import RoutingRule
from src.domain.routing_config import RoutingConfig, Target


def config_with(*rules: RoutingRule) -> RoutingConfig:
    return RoutingConfig(
        targets={
            "apt_group": Target("apt_group", "messenger_bot_r", {"room": "민원방"}),
            "admin_me": Target("admin_me", "kakao_memo", {}),
        },
        rules=rules,
    )


ALL_TO_GROUP = RoutingRule(name="전체", source="*", targets=("apt_group",))
PARKING_TO_ADMIN = RoutingRule(name="주차", source="*", keywords=("주차",), targets=("admin_me",))


def test_one_notification_per_post_under_threshold(make_post):
    posts = [make_post(post_id="1"), make_post(post_id="2")]

    notifications = plan_notifications(posts, config_with(ALL_TO_GROUP))

    assert [n.dedup_key for n in notifications] == [
        "naver_cafe:1:apt_group",
        "naver_cafe:2:apt_group",
    ]
    assert all(n.target.id == "apt_group" for n in notifications)
    assert notifications[0].post_identities == (("naver_cafe", "1"),)


def test_post_routed_to_two_targets_gets_two_notifications(make_post):
    post = make_post(post_id="7", title="주차 문의")

    notifications = plan_notifications([post], config_with(ALL_TO_GROUP, PARKING_TO_ADMIN))

    assert {n.dedup_key for n in notifications} == {
        "naver_cafe:7:apt_group",
        "naver_cafe:7:admin_me",
    }


def test_unmatched_posts_produce_nothing(make_post):
    assert plan_notifications([make_post(title="엘리베이터")], config_with(PARKING_TO_ADMIN)) == []


def test_batches_per_target_over_threshold(make_post):
    posts = [make_post(post_id=str(i), title=f"주차{i}") for i in range(6)]
    posts.append(make_post(post_id="99", title="엘리베이터"))

    notifications = plan_notifications(
        posts, config_with(ALL_TO_GROUP, PARKING_TO_ADMIN), batch_threshold=5
    )

    by_target = {n.target.id: n for n in notifications}
    assert len(notifications) == 2
    assert by_target["apt_group"].text.startswith("[민원알리미] 새 글 7건")
    assert by_target["admin_me"].text.startswith("[민원알리미] 새 글 6건")
    assert by_target["apt_group"].dedup_key.startswith("batch:apt_group:")
    assert len(by_target["apt_group"].post_identities) == 7


def test_batch_dedup_key_is_stable_regardless_of_order(make_post):
    posts = [make_post(post_id=str(i)) for i in range(6)]
    config = config_with(ALL_TO_GROUP)

    forward = plan_notifications(posts, config, batch_threshold=5)[0].dedup_key
    backward = plan_notifications(list(reversed(posts)), config, batch_threshold=5)[0].dedup_key

    assert forward == backward


def test_notifications_within_target_are_oldest_first(make_post):
    newer = make_post(post_id="2", created_at=datetime(2026, 11, 30, 5, tzinfo=UTC))
    older = make_post(post_id="1", created_at=datetime(2026, 11, 30, 4, tzinfo=UTC))

    notifications = plan_notifications([newer, older], config_with(ALL_TO_GROUP))

    assert [n.dedup_key for n in notifications] == [
        "naver_cafe:1:apt_group",
        "naver_cafe:2:apt_group",
    ]


def test_summary_limit_is_applied(make_post):
    post = make_post(content_summary="가" * 50)

    text = plan_notifications([post], config_with(ALL_TO_GROUP), summary_limit=10)[0].text

    assert ("가" * 10 + "…") in text


def test_kakao_memo_message_fits_in_one_kakao_message(make_post):
    post = make_post(post_id="7", title="주차 문의", content_summary="가" * 150)

    notifications = plan_notifications([post], config_with(ALL_TO_GROUP, PARKING_TO_ADMIN))

    by_target = {n.target.id: n.text for n in notifications}
    assert len(by_target["admin_me"]) <= 200
    assert by_target["admin_me"].endswith(post.url)
    # 단톡방은 길이 제한이 없어 요약 100자를 그대로 싣는다
    assert ("가" * 100 + "…") in by_target["apt_group"]


def test_empty_posts_produce_nothing():
    assert plan_notifications([], config_with(ALL_TO_GROUP)) == []
