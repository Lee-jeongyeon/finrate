from decimal import Decimal

import pytest

from app.domain.interest import calc_deposit, calc_saving


def test_deposit_simple_reference_case():
    # 명세의 검증용 정답 케이스
    r = calc_deposit(Decimal("10000000"), 12, Decimal("3.5"))
    assert r.principal == Decimal("10000000")
    assert r.gross_interest == Decimal("350000")
    assert r.tax == Decimal("53900")
    assert r.net_interest == Decimal("296100")
    assert r.net_amount == Decimal("10296100")


def test_deposit_compound():
    # 기대값은 Fraction 정확 연산으로 독립 검증한 값
    r = calc_deposit(10_000_000, 12, "3.5", compound=True)
    assert r.gross_interest == Decimal("355669")
    assert r.tax == Decimal("54773")
    assert r.net_amount == r.principal + r.gross_interest - r.tax


def test_saving_simple():
    # 월 100만 원, 12개월, 3.0%: 1,000,000 × 0.0025 × 78 = 195,000
    r = calc_saving(1_000_000, 12, "3.0")
    assert r.principal == Decimal("12000000")
    assert r.gross_interest == Decimal("195000")
    assert r.tax == Decimal("30030")
    assert r.net_amount == Decimal("12164970")


def test_saving_compound_is_more_than_simple():
    simple = calc_saving(1_000_000, 12, "3.0")
    comp = calc_saving(1_000_000, 12, "3.0", compound=True)
    assert comp.gross_interest > simple.gross_interest


def test_zero_rate_gives_no_interest():
    r = calc_deposit(1_000_000, 6, 0)
    assert r.gross_interest == 0 and r.tax == 0 and r.net_amount == Decimal("1000000")


def test_results_are_decimal_and_whole_won():
    r = calc_deposit("1234567", 7, "2.77", compound=True)
    for v in (r.principal, r.gross_interest, r.tax, r.net_interest, r.net_amount):
        assert isinstance(v, Decimal)
        assert v == v.to_integral_value()


@pytest.mark.parametrize("func", [calc_deposit, calc_saving])
@pytest.mark.parametrize(
    "amount, months, rate",
    [(0, 12, 3), (-1, 12, 3), (1000, 0, 3), (1000, -3, 3), (1000, 12, -0.1), (1000, 1.5, 3), ("abc", 12, 3)],
)
def test_invalid_input_raises_value_error(func, amount, months, rate):
    with pytest.raises(ValueError):
        func(amount, months, rate)
