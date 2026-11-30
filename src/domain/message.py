import re
from collections.abc import Sequence

from src.domain.kst import KST
from src.domain.post import Post

SOURCE_LABELS = {
    "naver_cafe": "네이버카페",
    "apartner": "아파트너",
}

DEFAULT_SUMMARY_LIMIT = 100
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


def format_post(post: Post, summary_limit: int = DEFAULT_SUMMARY_LIMIT) -> str:
    written_at = post.created_at.astimezone(KST).strftime("%m/%d %H:%M")
    meta = f"{post.author} · {written_at}" if post.author else written_at
    lines = [_headline(post), meta]
    summary = _summarize(post.content_summary, summary_limit)
    if summary:
        lines.append(summary)
    lines.append(post.url)
    return "\n".join(lines)


def _format_batch(posts: Sequence[Post]) -> str:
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
        return [_format_batch(ordered)]
    return [format_post(p, summary_limit) for p in ordered]
