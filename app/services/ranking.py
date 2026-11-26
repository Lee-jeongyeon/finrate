"""저장된 금리 스냅샷을 세후 수령액 기준으로 정렬한다.

계산은 순수 함수(app.domain.interest)에 맡기고, 여기서는 DB 조회와 조합만 한다.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import FrozenSet, List, Optional, Tuple

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.domain.conditions import TAG_LABELS, applied_rate, extract_tags
from app.domain.interest import calc_deposit, calc_saving
from app.models import DEPOSIT, Product, RateSnapshot

TERMS = (1, 3, 6, 12, 24, 36)  # API에 존재하는 가입기간(개월)
MAX_ROWS = 50


@dataclass(frozen=True)
class RankedRow:
    rank: int
    bank: str
    product: str
    rate_type: str            # 단리/복리
    rsrv_type: str            # 정액적립/자유적립/""(예금)
    base_rate: Decimal        # 기본금리
    max_rate: Optional[Decimal]  # 최고우대금리
    applied_rate: Decimal     # 사용자가 체크한 조건으로 정해진 적용 금리
    rate_status: str          # max / base / unknown (app.domain.conditions 참고)
    tags: Tuple[Tuple[str, str, bool], ...]  # (태그, 표시 이름, 사용자가 체크했는지)
    spcl_cnd: str             # 우대조건 원문
    net_interest: Decimal
    net_amount: Decimal       # 적용 금리 기준 세후 수령액 (정렬 기준)


def latest_snapshot_date(session: Session, product_type: Optional[str] = None) -> Optional[date]:
    stmt = select(func.max(RateSnapshot.snapshot_date))
    if product_type:
        stmt = stmt.where(RateSnapshot.product_type == product_type)
    return session.scalar(stmt)


def _calc(product_type: str, amount: Decimal, months: int, rate: Decimal, compound: bool):
    fn = calc_deposit if product_type == DEPOSIT else calc_saving
    return fn(amount, months, rate, compound=compound)


def rank_products(
    session: Session, product_type: str, amount: Decimal, months: int, checked: FrozenSet[str] = frozenset()
) -> Tuple[Optional[date], List[RankedRow]]:
    """(기준일, 순위 목록). 데이터가 없으면 (None, [])."""
    base_date = latest_snapshot_date(session, product_type)
    if base_date is None:
        return None, []
    rows = session.execute(
        select(RateSnapshot, Product)
        .join(Product, and_(
            Product.fin_co_no == RateSnapshot.fin_co_no,
            Product.fin_prdt_cd == RateSnapshot.fin_prdt_cd,
            Product.product_type == RateSnapshot.product_type,
        ))
        .where(
            RateSnapshot.snapshot_date == base_date,
            RateSnapshot.product_type == product_type,
            RateSnapshot.save_trm == months,
        )
    ).all()

    computed = []
    for snap, prod in rows:
        compound = snap.intr_rate_type == "M"
        tags = extract_tags(prod.spcl_cnd)
        rate, status = applied_rate(snap.intr_rate, snap.intr_rate2, tags, checked)
        result = _calc(product_type, amount, months, rate, compound)
        computed.append((result, rate, status, tags, snap, prod))
    # 적용 금리 기준 세후 수령액 내림차순, 동률이면 은행·상품명으로 고정해 순서가 흔들리지 않게 한다.
    computed.sort(key=lambda c: (-c[0].net_amount, c[5].kor_co_nm, c[5].fin_prdt_nm))

    ranked = []
    for i, (result, rate, status, tags, snap, prod) in enumerate(computed[:MAX_ROWS], start=1):
        ranked.append(RankedRow(
            rank=i, bank=prod.kor_co_nm, product=prod.fin_prdt_nm,
            rate_type="복리" if snap.intr_rate_type == "M" else "단리",
            rsrv_type={"S": "정액적립", "F": "자유적립"}.get(snap.rsrv_type, ""),
            base_rate=snap.intr_rate, max_rate=snap.intr_rate2,
            applied_rate=rate, rate_status=status,
            tags=tuple((t, TAG_LABELS[t], t in checked) for t in TAG_LABELS if t in tags),
            spcl_cnd=(prod.spcl_cnd or "").strip(),
            net_interest=result.net_interest, net_amount=result.net_amount,
        ))
    return base_date, ranked
