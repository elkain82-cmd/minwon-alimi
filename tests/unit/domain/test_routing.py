import pytest

from src.domain.errors import BusinessError, InvalidRoutingRuleError
from src.domain.routing import RoutingRule, route


def rule(**overrides) -> RoutingRule:
    fields = {
        "name": "주차 민원",
        "source": "naver_cafe",
        "keywords": ("주차",),
        "targets": ("apt_group",),
    }
    fields.update(overrides)
    return RoutingRule(**fields)


class TestRuleMatching:
    def test_matches_keyword_in_title(self, make_post):
        assert rule().matches(make_post(title="주차장 조명 고장"))

    def test_does_not_match_other_source(self, make_post):
        assert not rule().matches(make_post(source="apartner", title="주차 문의"))

    def test_wildcard_source_matches_any_source(self, make_post):
        assert rule(source="*").matches(make_post(source="apartner", title="주차 문의"))

    def test_empty_keywords_match_every_post_of_source(self, make_post):
        assert rule(keywords=()).matches(make_post(title="엘리베이터 소음"))

    def test_any_keyword_is_enough(self, make_post):
        assert rule(keywords=("소음", "주차")).matches(make_post(title="층간 소음"))

    def test_ignores_case_and_whitespace(self, make_post):
        assert rule(keywords=("cctv", "주 차")).matches(make_post(title="CCTV 확인 요청"))
        assert rule(keywords=("주 차",)).matches(make_post(title="주차 문의"))

    def test_searches_title_only_by_default(self, make_post):
        post = make_post(title="문의드립니다", content_summary="주차 관련입니다")

        assert not rule().matches(post)

    def test_searches_configured_fields(self, make_post):
        post = make_post(title="문의드립니다", content_summary="주차 관련입니다")

        assert rule(match_fields=("title", "content_summary")).matches(post)

    def test_exclude_keyword_wins_over_keyword(self, make_post):
        post = make_post(title="[공지] 주차 등록 안내")

        assert not rule(exclude_keywords=("공지",)).matches(post)

    def test_exclude_keyword_applies_with_empty_keywords(self, make_post):
        assert not rule(keywords=(), exclude_keywords=("공지",)).matches(
            make_post(title="공지사항")
        )


class TestRuleValidation:
    def test_requires_at_least_one_target(self):
        with pytest.raises(InvalidRoutingRuleError):
            rule(targets=())

    def test_requires_source(self):
        with pytest.raises(InvalidRoutingRuleError):
            rule(source=" ")

    def test_rejects_unknown_match_field(self):
        with pytest.raises(InvalidRoutingRuleError):
            rule(match_fields=("title", "password"))

    def test_rejects_blank_keyword(self):
        # 빈 키워드는 정규화 후 모든 글에 부분 일치해 의도치 않은 전체 발송이 된다
        with pytest.raises(InvalidRoutingRuleError):
            rule(keywords=("주차", " "))

    def test_error_is_business_error(self):
        assert issubclass(InvalidRoutingRuleError, BusinessError)


class TestRoute:
    def test_returns_targets_of_all_matching_rules_in_order(self, make_post):
        rules = [
            rule(name="주차", keywords=("주차",), targets=("apt_group",)),
            rule(name="전체", source="*", keywords=(), targets=("admin_me",)),
        ]

        assert route(make_post(title="주차 문의"), rules) == ["apt_group", "admin_me"]

    def test_deduplicates_targets(self, make_post):
        rules = [
            rule(name="a", targets=("apt_group",)),
            rule(name="b", keywords=(), targets=("apt_group", "admin_me")),
        ]

        assert route(make_post(title="주차 문의"), rules) == ["apt_group", "admin_me"]

    def test_returns_empty_list_when_nothing_matches(self, make_post):
        assert route(make_post(title="엘리베이터"), [rule()]) == []

    def test_returns_empty_list_without_rules(self, make_post):
        assert route(make_post(), []) == []
