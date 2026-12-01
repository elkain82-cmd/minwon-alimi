import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from src.domain.message import (
    DEFAULT_BATCH_THRESHOLD,
    DEFAULT_SUMMARY_LIMIT,
    format_batch,
    format_post,
)
from src.domain.post import Post
from src.domain.routing_config import RoutingConfig, Target

# 카카오 "나에게 보내기" 텍스트는 200자까지라, 넘으면 글 1건이 메시지 여러 개로 나뉜다
MESSAGE_LENGTH_LIMITS = {"kakao_memo": 200}


@dataclass(frozen=True, slots=True)
class Notification:
    target: Target
    text: str
    # 큐의 UNIQUE 제약에 쓰여, 재시도로 같은 알림이 다시 적재되어도 한 번만 발송되게 한다
    dedup_key: str
    post_identities: tuple[tuple[str, str], ...]


def _batch_key(target_id: str, posts: Sequence[Post]) -> str:
    joined = ",".join(
        sorted(f"{source}:{post_id}" for source, post_id in (p.identity for p in posts))
    )
    digest = hashlib.sha1(joined.encode("utf-8")).hexdigest()[:16]
    return f"batch:{target_id}:{digest}"


def plan_notifications(
    posts: Sequence[Post],
    config: RoutingConfig,
    batch_threshold: int = DEFAULT_BATCH_THRESHOLD,
    summary_limit: int = DEFAULT_SUMMARY_LIMIT,
) -> list[Notification]:
    grouped: dict[str, list[Post]] = {}
    targets: dict[str, Target] = {}
    for post in sorted(posts, key=lambda p: p.created_at):
        for target in config.targets_for(post):
            grouped.setdefault(target.id, []).append(post)
            targets[target.id] = target

    notifications: list[Notification] = []
    for target_id, target_posts in grouped.items():
        target = targets[target_id]
        if len(target_posts) > batch_threshold:
            notifications.append(
                Notification(
                    target=target,
                    text=format_batch(target_posts),
                    dedup_key=_batch_key(target_id, target_posts),
                    post_identities=tuple(p.identity for p in target_posts),
                )
            )
            continue
        notifications.extend(
            Notification(
                target=target,
                text=format_post(post, summary_limit, MESSAGE_LENGTH_LIMITS.get(target.type)),
                dedup_key=f"{post.source}:{post.post_id}:{target_id}",
                post_identities=(post.identity,),
            )
            for post in target_posts
        )
    return notifications
