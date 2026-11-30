from datetime import UTC, datetime

import pytest

from src.domain.errors import BusinessError, InvalidPostError


def test_creates_post_with_required_fields(make_post):
    post = make_post()

    assert post.source == "naver_cafe"
    assert post.post_id == "15955"
    assert post.created_at.tzinfo is not None


def test_post_is_immutable(make_post):
    post = make_post()

    with pytest.raises(AttributeError):
        post.title = "변경"  # type: ignore[misc]


def test_summary_and_category_are_optional(make_post):
    post = make_post(content_summary="", category="")

    assert post.content_summary == ""
    assert post.category == ""


def test_rejects_naive_datetime(make_post):
    with pytest.raises(InvalidPostError):
        make_post(created_at=datetime(2026, 11, 30, 13, 5))


@pytest.mark.parametrize("field", ["source", "post_id", "title", "url"])
def test_rejects_blank_required_field(make_post, field):
    with pytest.raises(InvalidPostError):
        make_post(**{field: "  "})


def test_invalid_post_error_is_business_error():
    assert issubclass(InvalidPostError, BusinessError)


def test_identity_key_combines_source_and_post_id(make_post):
    assert make_post().identity == ("naver_cafe", "15955")


def test_normalizes_created_at_to_utc(make_post):
    from datetime import timedelta, timezone

    kst = timezone(timedelta(hours=9))
    post = make_post(created_at=datetime(2026, 11, 30, 13, 5, tzinfo=kst))

    assert post.created_at == datetime(2026, 11, 30, 4, 5, tzinfo=UTC)
    assert post.created_at.utcoffset() == timedelta(0)
