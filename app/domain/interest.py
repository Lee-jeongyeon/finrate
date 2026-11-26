"""이자 계산 도메인 로직.

DB·HTTP를 전혀 모르는 순수 함수만 둔다. (테스트가 쉽고, 금리 수집/화면과 독립적)
"""
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

# 이자소득세 15.4% (소득세 14% + 지방소득세 1.4%). 비과세·세금우대는 MVP 제외.
TAX_RATE = Decimal("0.154")
_WON = Decimal("1")


@dataclass(frozen=True)
class InterestResult:
    principal: Decimal        # 원금 합계
    gross_interest: Decimal   # 세전 이자
    tax: Decimal              # 이자소득세
    net_interest: Decimal     # 세후 이자
    net_amount: Decimal       # 세후 수령액 (원금 + 세후 이자)


def _to_decimal(value, name: str) -> Decimal:
    # 금융 계산에서 float는 오차가 생기므로 쓰지 않는다.
    # 혹시 float가 들어와도 str을 거쳐 변환해 0.1 같은 값이 깨지지 않게 한다.
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"{name} 값이 올바르지 않습니다: {value!r}") from exc


def _floor_won(value: Decimal) -> Decimal:
    # 원 미만 절사. 은행도 이자를 절사하는 것이 일반적이라 ROUND_DOWN을 쓴다.
    return value.quantize(_WON, rounding=ROUND_DOWN)


def _validate(amount, months, annual_rate, amount_name: str):
    amt = _to_decimal(amount, amount_name)
    rate = _to_decimal(annual_rate, "금리")
    if not amt.is_finite() or amt <= 0:
        raise ValueError(f"{amount_name}은(는) 0보다 커야 합니다.")
    if isinstance(months, bool) or not isinstance(months, int) or months <= 0:
        raise ValueError("기간(개월)은 0보다 큰 정수여야 합니다.")
    if not rate.is_finite() or rate < 0:
        raise ValueError("금리는 0 이상이어야 합니다.")
    return amt, rate / Decimal(100)


def _build_result(principal: Decimal, raw_interest: Decimal) -> InterestResult:
    # 세전 이자를 먼저 절사하고, 그 값으로 세금을 절사한다.
    # (세금을 따로 반올림하면 세전-세금 합이 어긋날 수 있어 순서를 고정)
    gross = _floor_won(raw_interest)
    tax = _floor_won(gross * TAX_RATE)
    net_interest = gross - tax
    return InterestResult(
        principal=principal,
        gross_interest=gross,
        tax=tax,
        net_interest=net_interest,
        net_amount=principal + net_interest,
    )


def calc_deposit(principal, months: int, annual_rate, compound: bool = False) -> InterestResult:
    """예금. compound=False: 단리, True: 월복리."""
    amt, r = _validate(principal, months, annual_rate, "원금")
    n = Decimal(months)
    if compound:
        raw = amt * ((1 + r / 12) ** months - 1)
    else:
        raw = amt * r * n / 12
    return _build_result(_floor_won(amt), raw)


def calc_saving(monthly, months: int, annual_rate, compound: bool = False) -> InterestResult:
    """적금(정액적립, 매월 말 납입 가정). compound=False: 단리, True: 월복리."""
    amt, r = _validate(monthly, months, annual_rate, "월 납입액")
    n = Decimal(months)
    if compound:
        # k번째 납입분은 k개월치 이자를 받는다는 공식: Σ 월납입액 × ((1+r/12)^k − 1)
        monthly_rate = 1 + r / 12
        raw = sum((amt * (monthly_rate ** k - 1) for k in range(1, months + 1)), Decimal(0))
    else:
        raw = amt * (r / 12) * n * (n + 1) / 2
    return _build_result(_floor_won(amt * n), raw)
