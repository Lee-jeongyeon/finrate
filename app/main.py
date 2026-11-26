import hmac
import logging
import re
from decimal import Decimal
from pathlib import Path
from typing import Callable, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.collector.runner import run_collection
from app.config import get_settings
from app.domain.conditions import TAG_LABELS, parse_checked
from app.db import init_db, make_engine, make_session_factory
from app.models import DEPOSIT, SAVING
from app.services.ranking import TERMS, latest_snapshot_date, rank_products
from app.storage import get_sync

logger = logging.getLogger(__name__)

MAX_AMOUNT = 1_000_000_000  # 10억 원. 비현실적 입력 방지
DEFAULT_AMOUNTS = {DEPOSIT: 10_000_000, SAVING: 500_000}  # 예금은 목돈, 적금은 월 납입액 기본값
DEFAULT_MONTHS = 12
TYPE_LABELS = {DEPOSIT: "예금(목돈 한 번에)", SAVING: "적금(매월 납입)"}

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["won"] = lambda v: f"{int(v):,}"


def korean_amount(value) -> str:
    """500000 -> '50만 원', 12345678 -> '1,234만 5,678원' (사용자가 읽기 쉬운 표기)."""
    n = int(value)
    eok, rest = divmod(n, 100_000_000)
    man, won = divmod(rest, 10_000)
    parts = ([f"{eok:,}억"] if eok else []) + ([f"{man:,}만"] if man else []) + ([f"{won:,}"] if won else [])
    text = " ".join(parts) or "0"
    return f"{text}원" if won else f"{text} 원"


templates.env.filters["korwon"] = korean_amount


def parse_amount(raw: Optional[str]) -> Decimal:
    """'10,000,000' 같은 입력을 검증해 Decimal로. 잘못되면 ValueError(사용자용 메시지)."""
    text = (raw or "").replace(",", "").replace(" ", "")
    if not re.fullmatch(r"\d{1,12}", text):
        raise ValueError("금액은 숫자로만 입력해 주세요. (예: 10000000)")
    value = int(text)
    if value <= 0:
        raise ValueError("금액은 0보다 커야 합니다.")
    if value > MAX_AMOUNT:
        raise ValueError(f"금액은 {MAX_AMOUNT:,}원 이하로 입력해 주세요.")
    return Decimal(value)


def parse_months(raw: Optional[str]) -> int:
    try:
        months = int((raw or "").strip())
    except ValueError:
        raise ValueError("기간을 목록에서 선택해 주세요.")
    if months not in TERMS:
        raise ValueError("선택할 수 없는 기간입니다. 목록에서 선택해 주세요.")
    return months


def create_app(database_url: Optional[str] = None, collect_fn: Optional[Callable[[], dict]] = None) -> FastAPI:
    app = FastAPI(title="FinRate")
    engine = make_engine(database_url or get_settings().database_url)
    init_db(engine)  # 앱 시작 시 테이블 생성 (빈 DB여도 /health가 200이 되게)
    session_factory = make_session_factory(engine)
    app.state.session_factory = session_factory  # 테스트 등에서 같은 DB에 접근하기 위해 노출

    def get_session():
        with session_factory() as session:
            yield session

    # 수집 실행 함수. 테스트에서는 가짜로 바꿔 끼운다.
    run = collect_fn or (lambda: run_collection(session_factory, sync=get_sync()))

    @app.post("/admin/collect")
    def admin_collect(x_admin_token: Optional[str] = Header(None)):
        expected = get_settings().admin_token
        # ADMIN_TOKEN이 비어 있으면 모든 요청을 거부한다. compare_digest로 타이밍 공격을 막는다.
        if not expected or not x_admin_token or not hmac.compare_digest(
            x_admin_token.encode(), expected.encode()
        ):
            raise HTTPException(status_code=401, detail="Unauthorized")
        try:
            return {"status": "ok", "result": run()}
        except Exception:
            logger.exception("수동 수집 실패")
            raise HTTPException(status_code=500, detail="collection failed")

    @app.get("/health")
    def health(session: Session = Depends(get_session)):
        # DB가 비어 있어도 200. 배포 직후 헬스체크 실패 = 배포 실패이므로 항상 응답한다.
        last = latest_snapshot_date(session)
        return {"status": "ok", "last_snapshot_date": last.isoformat() if last else None}

    @app.get("/")
    def index(
        request: Request,
        # 잘못된 값이 와도 FastAPI가 422를 내지 않도록 str로 받고 직접 검증한다.
        type: str = Query(DEPOSIT),
        amount: Optional[str] = Query(None),
        months: Optional[str] = Query(None),
        # conds=salary,card 와 conds=salary&conds=card 둘 다 허용 (폼은 후자로 보낸다)
        conds: Optional[List[str]] = Query(None),
        session: Session = Depends(get_session),
    ):
        error = None
        checked = parse_checked(conds)  # 알려진 태그만 통과
        product_type = type if type in (DEPOSIT, SAVING) else DEPOSIT
        amount_text = amount if amount is not None else str(DEFAULT_AMOUNTS[product_type])
        months_text = months if months is not None else str(DEFAULT_MONTHS)
        base_date, rows, summary = latest_snapshot_date(session, product_type), [], None
        try:
            amt, mon = parse_amount(amount_text), parse_months(months_text)
            base_date, rows = rank_products(session, product_type, amt, mon, checked)
            # 결과 위에 "어떤 조건으로 계산했는지" 보여주기 위한 요약
            summary = {"amount": amt, "months": mon, "total": amt * mon,
                       "conds": [label for tag, label in TAG_LABELS.items() if tag in checked]}
        except ValueError as exc:
            error = str(exc)
        return templates.TemplateResponse(request, "index.html", {
            "error": error, "rows": rows, "base_date": base_date,
            "product_type": product_type, "type_labels": TYPE_LABELS,
            "amount": amount_text, "months": months_text, "terms": TERMS, "summary": summary,
            "default_amounts": DEFAULT_AMOUNTS, "checked": checked, "cond_labels": list(TAG_LABELS.items()),
        })

    return app


app = create_app()
