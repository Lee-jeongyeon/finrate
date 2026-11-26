import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collector.client import FinlifeClient
from app.models import DEPOSIT, SAVING, Product, RateSnapshot

logger = logging.getLogger(__name__)


def today_kst(tz: str = "Asia/Seoul") -> date:
    return datetime.now(ZoneInfo(tz)).date()


def _dec(value) -> Optional[Decimal]:
    # API가 JSON 실수(2.7)로 주므로 str을 거쳐 Decimal로 바꿔 float 오차를 피한다.
    return None if value is None else Decimal(str(value))


def store_products(session: Session, product_type: str, bases: List[Dict]) -> int:
    existing = {
        (p.fin_co_no, p.fin_prdt_cd): p
        for p in session.scalars(select(Product).where(Product.product_type == product_type))
    }
    for b in bases:
        key = (b["fin_co_no"], b["fin_prdt_cd"])
        fields = dict(
            kor_co_nm=b.get("kor_co_nm") or "", fin_prdt_nm=b.get("fin_prdt_nm") or "",
            join_way=b.get("join_way"), spcl_cnd=b.get("spcl_cnd"),
            join_member=b.get("join_member"), max_limit=_dec(b.get("max_limit")),
        )
        if key in existing:
            for k, v in fields.items():
                setattr(existing[key], k, v)
        else:
            obj = Product(fin_co_no=key[0], fin_prdt_cd=key[1], product_type=product_type, **fields)
            session.add(obj)
            existing[key] = obj
    return len(bases)


def store_snapshots(session: Session, product_type: str, options: List[Dict], snapshot_date: date) -> int:
    """멱등 upsert: 조회 후 있으면 update, 없으면 insert.

    DB 전용 문법(ON DUPLICATE KEY 등)을 쓰면 SQLite/MySQL 중 한쪽에서 깨지므로
    표준 ORM만 쓴다. 해당 일자 스냅샷을 한 번에 읽어 dict로 찾아 쿼리 수를 줄인다.
    """
    existing = {
        (s.fin_co_no, s.fin_prdt_cd, s.intr_rate_type, s.save_trm, s.rsrv_type): s
        for s in session.scalars(
            select(RateSnapshot).where(
                RateSnapshot.snapshot_date == snapshot_date,
                RateSnapshot.product_type == product_type,
            )
        )
    }
    saved = 0
    for o in options:
        if o.get("intr_rate") is None:  # 기본금리가 없는 옵션은 비교 불가라 건너뜀
            continue
        key = (
            o["fin_co_no"], o["fin_prdt_cd"], o["intr_rate_type"], int(o["save_trm"]),
            (o.get("rsrv_type") or "") if product_type == SAVING else "",
        )
        rate, rate2 = _dec(o["intr_rate"]), _dec(o.get("intr_rate2"))
        if key in existing:
            existing[key].intr_rate, existing[key].intr_rate2 = rate, rate2
        else:
            obj = RateSnapshot(
                snapshot_date=snapshot_date, fin_co_no=key[0], fin_prdt_cd=key[1],
                product_type=product_type, intr_rate_type=key[2], save_trm=key[3],
                rsrv_type=key[4], intr_rate=rate, intr_rate2=rate2,
            )
            session.add(obj)
            existing[key] = obj
        saved += 1
    return saved


def collect(session: Session, client: FinlifeClient, snapshot_date: Optional[date] = None) -> Dict[str, Dict[str, int]]:
    snapshot_date = snapshot_date or today_kst()
    summary = {}
    for product_type in (DEPOSIT, SAVING):
        bases, options = client.fetch_all(product_type)
        if not bases and not options:
            # 수집 실패 시 기존 데이터를 건드리지 않는다.
            logger.error("%s 수집 결과가 비어 있어 저장을 건너뜁니다.", product_type)
            summary[product_type] = {"products": 0, "snapshots": 0}
            continue
        products = store_products(session, product_type, bases)
        snapshots = store_snapshots(session, product_type, options, snapshot_date)
        session.commit()  # 상품 종류별로 커밋: 한쪽이 실패해도 다른 쪽은 보존
        summary[product_type] = {"products": products, "snapshots": snapshots}
        logger.info("%s 저장 완료: 상품 %d, 금리 %d (기준일 %s)", product_type, products, snapshots, snapshot_date)
    return summary
