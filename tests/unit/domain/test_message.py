from datetime import UTC, datetime

import pytest

from src.domain.message import build_messages, format_post


@pytest.fixture
def newer_and_older(make_post):
    newer = make_post(post_id="2", title="나중", created_at=datetime(2026, 11, 30, 5, tzinfo=UTC))
    older = make_post(post_id="1", title="먼저", created_at=datetime(2026, 11, 30, 4, tzinfo=UTC))
    return newer, older


class TestFormatPost:
    def test_contains_source_label_category_and_title(self, make_post):
        text = format_post(make_post())

        assert text.splitlines()[0] == "[네이버카페] [시설] 주차장 조명이 꺼져 있어요"

    def test_shows_author_and_time_in_kst(self, make_post):
        # created_at 04:05 UTC == 13:05 KST
        assert "101동주민 · 11/30 13:05" in format_post(make_post())

    def test_includes_summary_and_url(self, make_post):
        text = format_post(make_post())

        assert "지하 2층 B구역 조명이 어제부터 꺼져 있습니다." in text
        assert text.splitlines()[-1] == make_post().url

    def test_truncates_summary_to_limit_with_ellipsis(self, make_post):
        text = format_post(make_post(content_summary="가" * 150), summary_limit=100)

        assert ("가" * 100 + "…") in text
        assert ("가" * 101) not in text

    def test_does_not_add_ellipsis_when_summary_fits(self, make_post):
        text = format_post(make_post(content_summary="가" * 100), summary_limit=100)

        assert ("가" * 100) in text
        assert "…" not in text

    def test_collapses_whitespace_in_summary(self, make_post):
        text = format_post(make_post(content_summary="첫 줄\n\n  둘째   줄"))

        assert "첫 줄 둘째 줄" in text

    def test_omits_summary_line_when_empty(self, make_post):
        text = format_post(make_post(content_summary=""))

        assert len(text.splitlines()) == 3

    def test_omits_category_when_empty(self, make_post):
        text = format_post(make_post(category=""))

        assert text.splitlines()[0] == "[네이버카페] 주차장 조명이 꺼져 있어요"

    def test_uses_source_name_when_label_unknown(self, make_post):
        text = format_post(make_post(source="unknown_board", category=""))

        assert text.startswith("[unknown_board] ")


class TestMaxLength:
    def test_summary_is_shortened_to_fit_with_url_intact(self, make_post):
        post = make_post(content_summary="가" * 150)

        text = format_post(post, max_length=200)

        assert len(text) <= 200
        lines = text.splitlines()
        assert lines[-1] == post.url
        assert lines[2].startswith("가") and lines[2].endswith("…")

    def test_summary_that_fits_is_kept_whole(self, make_post):
        text = format_post(make_post(content_summary="짧은 내용"), max_length=200)

        assert "짧은 내용" in text
        assert "…" not in text

    def test_summary_is_dropped_when_too_little_room(self, make_post):
        post = make_post(title="제" * 120, content_summary="가" * 50)

        text = format_post(post, max_length=200)

        assert len(text.splitlines()) == 3
        assert "가" not in text

    def test_without_max_length_summary_limit_applies(self, make_post):
        text = format_post(make_post(content_summary="가" * 150), summary_limit=100)

        assert ("가" * 100 + "…") in text


class TestBuildMessages:
    def test_returns_one_message_per_post_up_to_threshold(self, make_post):
        posts = [make_post(post_id=str(i)) for i in range(5)]

        assert len(build_messages(posts, batch_threshold=5)) == 5

    def test_returns_single_batch_message_over_threshold(self, make_post):
        posts = [make_post(post_id=str(i), title=f"제목{i}") for i in range(6)]

        messages = build_messages(posts, batch_threshold=5)

        assert len(messages) == 1
        assert messages[0].startswith("[민원알리미] 새 글 6건")
        assert all(f"제목{i}" in messages[0] for i in range(6))

    def test_batch_lists_posts_oldest_first(self, newer_and_older):
        newer, older = newer_and_older

        message = build_messages([newer, older] * 3, batch_threshold=5)[0]

        assert message.index("먼저") < message.index("나중")

    def test_individual_messages_are_oldest_first(self, newer_and_older):
        newer, older = newer_and_older

        messages = build_messages([newer, older])

        assert "먼저" in messages[0]
        assert "나중" in messages[1]

    def test_returns_empty_list_for_no_posts(self):
        assert build_messages([]) == []
