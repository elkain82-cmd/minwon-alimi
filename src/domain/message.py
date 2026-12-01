import re
from collections.abc import Sequence

from src.domain.kst import KST
from src.domain.post import Post

SOURCE_LABELS = {
    "naver_cafe": "네이버카페",
    "apartner": "아파트너",
}

DEFAULT_SUMMARY_LIMIT = 100
# 이보다 짧게 잘린 요약은 내용을 짐작할 수 없어 아예 싣지 않는다
MIN_SUMMARY_LENGTH = 10
DEFAULT_BATCH_THRESHOLD = 5
_WHITESPACE = re.compile(r"\s+")


def _label(post: Post) -> str:
    return SOURCE_LABELS.get(post.source, post.source)


def _headline(post: Post) -> str:
    category = f"[{post.category}] " if post.category else ""
    return f"[{_label(post)}] {category}{post.title}"


def _summarize(text: str, limit: int) -> str:
    collapsed = _WHITESPACE.sub(" ", text).strip()
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit] + "…"


def format_post(
    post: Post, summary_limit: int = DEFAULT_SUMMARY_LIMIT, max_length: int | None = None
) -> str:
    """max_length가 있으면 제목·주소는 그대로 두고 요약만 줄여 그 안에 맞춘다."""
    written_at = post.created_at.astimezone(KST).strftime("%m/%d %H:%M")
    meta = f"{post.author} · {written_at}" if post.author else written_at
    lines = [_headline(post), meta]
    if max_length is not None:
        # 요약 줄의 줄바꿈 1자와 말줄임표 1자를 뺀 나머지가 요약에 쓸 수 있는 길이다
        room = max_length - len("\n".join([*lines, post.url])) - 2
        summary_limit = min(summary_limit, room)
    summary = (
        _summarize(post.content_summary, summary_limit)
        if summary_limit >= MIN_SUMMARY_LENGTH
        else ""
    )
    if summary:
        lines.append(summary)
    lines.append(post.url)
    return "\n".join(lines)


def format_batch(posts: Sequence[Post]) -> str:
    lines = [f"[민원알리미] 새 글 {len(posts)}건"]
    for post in posts:
        lines.append(f"- {_headline(post)}")
        lines.append(f"  {post.url}")
    return "\n".join(lines)


def build_messages(
    posts: Sequence[Post],
    batch_threshold: int = DEFAULT_BATCH_THRESHOLD,
    summary_limit: int = DEFAULT_SUMMARY_LIMIT,
) -> list[str]:
    if not posts:
        return []
    ordered = sorted(posts, key=lambda p: p.created_at)
    # 누락 실행 후 한꺼번에 몰린 글을 개별 발송하면 단톡방이 도배되므로 묶어서 보낸다
    if len(ordered) > batch_threshold:
        return [format_batch(ordered)]
    return [format_post(p, summary_limit) for p in ordered]
