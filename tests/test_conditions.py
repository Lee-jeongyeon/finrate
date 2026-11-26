from decimal import Decimal as D

import pytest

from app.domain.conditions import (
    STATUS_BASE, STATUS_MAX, STATUS_UNKNOWN, applied_rate, extract_tags, parse_checked,
)


@pytest.mark.parametrize("text, expected", [
    (None, set()),
    ("", set()),
    ("   \n ", set()),
    ("해당없음", set()),
    ("해당사항 없음", set()),                      # 실제 API 응답의 표기
    ("급여 이체 시 연 0.5%p", {"salary"}),
    ("월급 통장으로 사용", {"salary"}),
    ("우리카드 신용/체크카드 결제 10만원 이상", {"card"}),
    ("공과금 자동이체 출금", {"autotransfer"}),
    ("첫거래 고객", {"first"}),
    ("신규고객 대상", {"first"}),
    ("최초 가입 시", {"first"}),
    ("마케팅 동의 후 유지", {"marketing"}),
    ("비대면 채널 가입", {"online"}),
    ("모바일 앱으로 가입", {"online"}),
    ("인터넷뱅킹 가입", {"online"}),
    ("급여이체+카드결제+자동이체", {"salary", "card", "autotransfer"}),
    ("1.급여/연금 이체:연 0.7%p\n나.공과금 자동이체\n2.마케팅 동의", {"salary", "autotransfer", "marketing"}),
    ("만기 시 연 0.2%p 제공", set()),              # 키워드 없음
])
def test_extract_tags(text, expected):
    assert extract_tags(text) == expected


def test_extract_tags_returns_a_set():
    assert isinstance(extract_tags("카드"), set)


# ---- 적용 금리 규칙 ----
def test_all_product_tags_checked_gets_max_rate():
    assert applied_rate(D("3.0"), D("4.0"), {"salary", "card"}, frozenset({"salary", "card"})) == (D("4.0"), STATUS_MAX)


def test_checked_superset_still_gets_max_rate():
    assert applied_rate(D("3.0"), D("4.0"), {"salary"}, frozenset({"salary", "card", "online"}))[0] == D("4.0")


def test_partial_match_gets_base_rate():
    assert applied_rate(D("3.0"), D("4.0"), {"salary", "card"}, frozenset({"salary"})) == (D("3.0"), STATUS_BASE)


def test_nothing_checked_gets_base_rate():
    assert applied_rate(D("3.0"), D("4.0"), {"salary"}, frozenset()) == (D("3.0"), STATUS_BASE)


def test_no_tags_but_higher_max_rate_is_unknown_and_uses_base():
    assert applied_rate(D("3.0"), D("4.0"), set(), frozenset({"salary", "card"})) == (D("3.0"), STATUS_UNKNOWN)


def test_no_tags_and_same_max_rate_is_plain_base():
    assert applied_rate(D("3.5"), D("3.5"), set(), frozenset()) == (D("3.5"), STATUS_BASE)


def test_missing_max_rate_uses_base():
    assert applied_rate(D("3.0"), None, {"salary"}, frozenset({"salary"})) == (D("3.0"), STATUS_BASE)


def test_parse_checked_filters_unknown_and_supports_both_forms():
    assert parse_checked(["salary,card", "online", "evil", ""]) == frozenset({"salary", "card", "online"})
    assert parse_checked(None) == frozenset()
