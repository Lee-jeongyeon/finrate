from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEPOSIT = "deposit"
SAVING = "saving"


class Base(DeclarativeBase):
    pass


class Product(Base):
    """상품 기본정보. (fin_co_no, fin_prdt_cd, product_type)이 유니크."""

    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("fin_co_no", "fin_prdt_cd", "product_type", name="uq_product"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    fin_co_no: Mapped[str] = mapped_column(String(20))
    fin_prdt_cd: Mapped[str] = mapped_column(String(50))
    product_type: Mapped[str] = mapped_column(String(10))  # deposit | saving
    kor_co_nm: Mapped[str] = mapped_column(String(100))
    fin_prdt_nm: Mapped[str] = mapped_column(String(200))
    join_way: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    spcl_cnd: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    join_member: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # 금액은 float 대신 Numeric(15, 0) (원 단위 정수)
    max_limit: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 0), nullable=True)


class RateSnapshot(Base):
    """일자별 금리 스냅샷. 같은 날 같은 옵션은 1행만 존재(멱등성)."""

    __tablename__ = "rate_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_date", "fin_co_no", "fin_prdt_cd", "product_type",
            "intr_rate_type", "save_trm", "rsrv_type",
            name="uq_rate_snapshot",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date)
    fin_co_no: Mapped[str] = mapped_column(String(20))
    fin_prdt_cd: Mapped[str] = mapped_column(String(50))
    product_type: Mapped[str] = mapped_column(String(10))
    intr_rate_type: Mapped[str] = mapped_column(String(1))  # S=단리, M=복리
    save_trm: Mapped[int] = mapped_column(Integer)
    # 예금은 빈 문자열. NULL은 유니크 제약에서 서로 다른 값으로 취급돼 중복을 못 막기 때문.
    rsrv_type: Mapped[str] = mapped_column(String(1), default="")
    # 금리는 float 대신 Numeric(5, 2)
    intr_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    intr_rate2: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
