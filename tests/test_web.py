from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import Product, RateSnapshot

DAY = date(2026, 11, 26)


@pytest.fixture
def app_env():
    return create_app("sqlite://")  # 인메모리: 네트워크·파일 없이 동작


def seed(app, products):
    """products: [(code, name, bank, rate, rate2, type, rate_type)]"""
    session = app.state.session_factory()
    for item in products:
        code, name, bank, rate, rate2, ptype, rtype = item[:7]
        spcl = item[7] if len(item) > 7 else None  # 우대조건 원문(선택)
        session.add(Product(fin_co_no="001", fin_prdt_cd=code, product_type=ptype,
                            kor_co_nm=bank, fin_prdt_nm=name, spcl_cnd=spcl))
        session.add(RateSnapshot(snapshot_date=DAY, fin_co_no="001", fin_prdt_cd=code,
                                 product_type=ptype, intr_rate_type=rtype, save_trm=12,
                                 rsrv_type="S" if ptype == "saving" else "",
                                 intr_rate=Decimal(rate), intr_rate2=Decimal(rate2) if rate2 else None))
    session.commit()
    session.close()


def test_health_ok_with_empty_db(app_env):
    r = TestClient(app_env).get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "last_snapshot_date": None}


def test_health_returns_last_snapshot_date(app_env):
    seed(app_env, [("A", "상품A", "가은행", "3.5", None, "deposit", "S")])
    assert TestClient(app_env).get("/health").json() == {"status": "ok", "last_snapshot_date": "2026-11-26"}


def test_index_empty_db_shows_message_and_footer(app_env):
    r = TestClient(app_env).get("/")
    assert r.status_code == 200
    assert "데이터 없음" in r.text
    assert "실제 금리와 조건은 각 금융회사에서 확인하세요" in r.text


def test_index_ranks_by_net_amount_and_shows_base_date(app_env):
    seed(app_env, [
        ("LOW", "낮은상품", "가은행", "3.0", None, "deposit", "S"),
        ("HIGH", "높은상품", "나은행", "3.5", "4.0", "deposit", "S"),
    ])
    r = TestClient(app_env).get("/", params={"type": "deposit", "amount": "10,000,000", "months": "12"})
    assert r.status_code == 200
    assert "2026-11-26" in r.text
    assert r.text.index("높은상품") < r.text.index("낮은상품")
    assert "10,296,100원" in r.text  # 명세의 정답 케이스(3.5%, 1,000만 원, 12개월)


def test_saving_tab_uses_saving_products(app_env):
    seed(app_env, [
        ("D", "예금상품", "가은행", "3.5", None, "deposit", "S"),
        ("S", "적금상품", "나은행", "3.0", None, "saving", "S"),
    ])
    r = TestClient(app_env).get("/", params={"type": "saving", "amount": "1000000", "months": "12"})
    assert "적금상품" in r.text and "예금상품" not in r.text
    assert "12,164,970원" in r.text  # 월 100만 원, 3.0% 단리, 12개월


@pytest.mark.parametrize("params, expected", [
    ({"amount": "abc"}, "숫자로만"),
    ({"amount": "0"}, "0보다"),
    ({"amount": "-5"}, "숫자로만"),
    ({"amount": "99999999999"}, "이하로"),
    ({"months": "7"}, "선택할 수 없는"),
    ({"months": "abc"}, "목록에서 선택"),
])
def test_invalid_input_shows_friendly_message_not_422(app_env, params, expected):
    r = TestClient(app_env).get("/", params=params)
    assert r.status_code == 200
    assert expected in r.text


def test_unknown_type_falls_back_to_deposit(app_env):
    assert TestClient(app_env).get("/", params={"type": "evil"}).status_code == 200


def test_product_name_is_html_escaped(app_env):
    seed(app_env, [("X", "<script>alert(1)</script>", "가은행", "3.0", None, "deposit", "S")])
    r = TestClient(app_env).get("/")
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;" in r.text


def test_condition_summary_shown_above_results_for_saving(app_env):
    seed(app_env, [("S", "적금상품", "나은행", "3.0", None, "saving", "S")])
    r = TestClient(app_env).get("/", params={"type": "saving", "amount": "500,000", "months": "12"})
    assert "월 50만 원 × 12개월" in r.text and "총 납입 600만 원" in r.text
    assert 'value="500,000"' in r.text  # 입력한 값이 입력칸에 그대로 남는다


def test_condition_summary_for_deposit(app_env):
    r = TestClient(app_env).get("/", params={"type": "deposit", "amount": "10000000", "months": "6"})
    assert "1,000만 원 × 6개월" in r.text


def test_no_summary_on_invalid_input(app_env):
    r = TestClient(app_env).get("/", params={"amount": "abc"})
    assert "기준 <" not in r.text and "예치 기준" not in r.text and 'value="abc"' in r.text


def test_saving_default_amount_is_monthly_500k(app_env):
    r = TestClient(app_env).get("/", params={"type": "saving"})
    assert 'value="500000"' in r.text and "월 50만 원 × 12개월" in r.text


def test_sort_basis_wording_is_unified(app_env):
    seed(app_env, [("A", "상품A", "가은행", "3.5", "4.0", "deposit", "S")])
    r = TestClient(app_env).get("/")
    assert "세후 수령액 순" in r.text
    assert "순위는 기본금리" not in r.text and "세후 수령액이 많은 순" not in r.text


@pytest.mark.parametrize("n, text", [(500000, "50만 원"), (10000000, "1,000만 원"), (12345678, "1,234만 5,678원"),
                                      (150000000, "1억 5,000만 원"), (999, "999원")])
def test_korean_amount_format(n, text):
    from app.main import korean_amount
    assert korean_amount(n) == text


# ---------- 우대조건 체크리스트 ----------
COND_SEED = [
    # (코드, 상품명, 은행, 기본, 최고, 종류, 방식, 우대조건 원문)
    ("SAL", "급여우대", "가은행", "3.0", "4.0", "deposit", "S", "급여 이체 시 연 1.0%p"),
    ("FLAT", "단순상품", "나은행", "3.5", "3.5", "deposit", "S", "해당사항 없음"),
    ("MIX", "복합우대", "다은행", "2.0", "5.0", "deposit", "S", "급여 이체 및 카드 사용"),
    ("UNK", "미상우대", "라은행", "3.0", "4.5", "deposit", "S", "만기 시 연 1.5%p"),
]


def order(text):
    names = ["급여우대", "단순상품", "복합우대", "미상우대"]
    return sorted((n for n in names if n in text), key=text.index)


def test_no_checks_uses_base_rate_for_everyone(app_env):
    seed(app_env, COND_SEED)
    text = TestClient(app_env).get("/").text
    assert order(text) == ["단순상품", "급여우대", "미상우대", "복합우대"]  # 3.5 > 3.0 = 3.0 > 2.0
    assert "조건 판단 불가" in text  # 태그 없이 우대금리만 높은 상품


def test_checked_all_tags_applies_max_rate_and_resorts(app_env):
    seed(app_env, COND_SEED)
    text = TestClient(app_env).get("/", params={"conds": "salary"}).text
    # 급여우대는 태그 {salary} 전부 충족 → 4.0%로 1위. 복합우대는 card 미충족 → 기본 2.0% 유지
    assert order(text)[0] == "급여우대"
    assert text.index("최고우대 적용") < text.index("단순상품")
    assert order(text)[-1] == "복합우대"


def test_partial_vs_full_condition_match(app_env):
    seed(app_env, COND_SEED)
    client = TestClient(app_env)
    partial = client.get("/", params={"conds": "salary"}).text
    full = client.get("/", params={"conds": "salary,card"}).text
    assert order(partial)[-1] == "복합우대"        # 일부만 충족 → 기본금리
    assert order(full)[0] == "복합우대"            # 전부 충족 → 5.0%


def test_unknown_condition_product_never_gets_max_rate(app_env):
    seed(app_env, COND_SEED)
    text = TestClient(app_env).get("/", params={"conds": "salary,card,autotransfer,first,marketing,online"}).text
    assert order(text).index("미상우대") > order(text).index("단순상품")  # 4.5%가 아니라 3.0% 적용


def test_conds_accepts_comma_and_repeated_forms_and_persists(app_env):
    client = TestClient(app_env)
    for params in ({"conds": "salary,card"}, [("conds", "salary"), ("conds", "card")]):
        text = client.get("/", params=params).text
        assert text.count("checked>") >= 2 or 'value="salary" checked' in text
        assert 'value="salary" checked' in text and 'value="card" checked' in text
        assert 'value="marketing" checked' not in text
        assert "급여 이체, 카드 사용 충족 가정" in text


def test_unknown_conds_values_are_ignored(app_env):
    text = TestClient(app_env).get("/", params={"conds": "salary,<img src=x onerror=PWN>,evil"}).text
    assert "PWN" not in text and "evil" not in text  # 알 수 없는 값은 화면에 에코되지 않는다
    assert 'value="salary" checked' in text


def test_row_shows_raw_condition_in_details_and_tags(app_env):
    seed(app_env, COND_SEED)
    text = TestClient(app_env).get("/").text
    assert "<details>" in text and "우대조건 원문" in text
    assert "급여 이체 시 연 1.0%p" in text
    assert "태그 없음" not in text  # 태그가 없는 상품은 아무 문구도 표시하지 않는다


def test_disclaimer_and_all_six_checkboxes_present(app_env):
    seed(app_env, COND_SEED)
    text = TestClient(app_env).get("/").text
    assert "우대조건은 키워드 기반 추정이며 실제 조건은 각 금융회사에서 확인하세요" in text
    assert text.count('name="conds"') == 6


def test_inputs_kept_in_form_and_summary(app_env):
    seed(app_env, COND_SEED)
    text = TestClient(app_env).get("/", params={"type": "deposit", "amount": "3,000,000", "months": "6"}).text
    assert 'value="3,000,000"' in text and '<option value="6" selected>' in text
    assert "300만 원 × 6개월" in text
