import logging
from datetime import date
from decimal import Decimal

import pytest
import requests
from sqlalchemy import func, select

from app.collector.client import FinlifeClient
from app.collector.service import collect
from app.db import init_db, make_engine, make_session_factory
from app.models import Product, RateSnapshot

KEY = "SECRET-KEY-1234"


class FakeResponse:
    def __init__(self, payload=None, status=200):
        self._payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} for url: https://x/?auth={KEY}")

    def json(self):
        return self._payload


class FakeHttp:
    """미리 정해 둔 응답/예외를 순서대로 돌려주는 가짜 requests."""

    def __init__(self, *items):
        self.items, self.calls = list(items), []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def page(bases, options, max_page=1, err="000"):
    return FakeResponse({"result": {"err_cd": err, "err_msg": "", "max_page_no": max_page,
                                    "baseList": bases, "optionList": options}})


def base(code="P1", co="001"):
    return {"fin_co_no": co, "fin_prdt_cd": code, "kor_co_nm": "테스트은행", "fin_prdt_nm": "상품" + code,
            "join_way": "인터넷", "spcl_cnd": "없음", "join_member": "개인", "max_limit": None}


def opt(code="P1", co="001", trm="12", rate=3.5, rate2=3.5, typ="S", rsrv=None):
    o = {"fin_co_no": co, "fin_prdt_cd": code, "intr_rate_type": typ, "save_trm": trm,
         "intr_rate": rate, "intr_rate2": rate2}
    if rsrv:
        o["rsrv_type"] = rsrv
    return o


def make_client(*items):
    http, sleeps = FakeHttp(*items), []
    return FinlifeClient(KEY, http=http, sleep=sleeps.append), http, sleeps


# ---------- client ----------
def test_retry_with_exponential_backoff_then_success():
    ok = page([base()], [opt()])
    client, http, sleeps = make_client(requests.ConnectionError("x"), FakeResponse(status=500), ok)
    bases, _ = client.fetch_all("deposit")
    assert len(bases) == 1
    assert sleeps == [1, 2]
    assert all(c["timeout"] == 10 for c in http.calls)


def test_gives_up_after_3_retries_and_masks_key(caplog):
    caplog.set_level(logging.INFO)
    client, http, sleeps = make_client(*[FakeResponse(status=500)] * 4)
    assert client.fetch_all("deposit") == ([], [])
    assert len(http.calls) == 4 and sleeps == [1, 2, 4]
    assert KEY not in caplog.text


def test_api_error_code_is_not_retried():
    client, http, sleeps = make_client(page([], [], err="010"))
    assert client.fetch_all("deposit") == ([], [])
    assert len(http.calls) == 1 and sleeps == []


def test_failed_middle_page_is_skipped_and_rest_continues():
    client, http, _ = make_client(
        page([base("A")], [opt("A")], max_page=3),
        *[FakeResponse(status=500)] * 4,  # 2페이지는 최종 실패
        page([base("C")], [opt("C")], max_page=3),
    )
    bases, options = client.fetch_all("deposit")
    assert [b["fin_prdt_cd"] for b in bases] == ["A", "C"]
    assert [p["params"]["pageNo"] for p in http.calls] == [1, 2, 2, 2, 2, 3]


# ---------- service ----------
@pytest.fixture
def session():
    engine = make_engine("sqlite://")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


DAY = date(2026, 11, 26)


def deposit_and_saving_client(rate=3.5):
    return make_client(
        page([base("D1")], [opt("D1", rate=rate), opt("D1", typ="M", rate=rate), opt("D1", trm="6", rate=None)]),
        page([base("S1")], [opt("S1", rsrv="S", rate=rate), opt("S1", rsrv="F", rate=rate)]),
    )[0]


def test_collect_saves_products_and_snapshots(session):
    summary = collect(session, deposit_and_saving_client(), DAY)
    assert summary == {"deposit": {"products": 1, "snapshots": 2}, "saving": {"products": 1, "snapshots": 2}}
    assert count(session, Product) == 2
    assert count(session, RateSnapshot) == 4  # intr_rate가 null인 옵션은 제외
    dep = session.scalars(select(RateSnapshot).where(RateSnapshot.product_type == "deposit")).first()
    assert dep.rsrv_type == "" and dep.intr_rate == Decimal("3.50")
    assert isinstance(dep.intr_rate, Decimal)


def test_running_twice_same_day_is_idempotent_and_updates_rate(session):
    collect(session, deposit_and_saving_client(3.5), DAY)
    collect(session, deposit_and_saving_client(4.0), DAY)
    assert count(session, Product) == 2
    assert count(session, RateSnapshot) == 4
    rates = {s.intr_rate for s in session.scalars(select(RateSnapshot))}
    assert rates == {Decimal("4.00")}


def test_new_day_adds_new_snapshots(session):
    collect(session, deposit_and_saving_client(), DAY)
    collect(session, deposit_and_saving_client(), date(2026, 11, 27))
    assert count(session, Product) == 2
    assert count(session, RateSnapshot) == 8


def test_failed_collection_keeps_existing_data(session):
    collect(session, deposit_and_saving_client(), DAY)
    failing = make_client(*[FakeResponse(status=500)] * 8)[0]
    collect(session, failing, DAY)
    assert count(session, RateSnapshot) == 4
