"""우대조건 원문(spcl_cnd)에서 키워드 기반으로 태그를 추정하고, 적용 금리를 정한다.

DB·HTTP를 모르는 순수 함수. LLM 해석이 아니라 단순 키워드 매칭이므로 '추정'이다.
(예: 문장에 "카드"가 있어도 카드 사용이 우대조건이 아닐 수 있다 → 화면에 추정임을 표시)
"""
from decimal import Decimal
from typing import FrozenSet, Iterable, Optional, Set, Tuple

# 태그 -> 키워드 목록. 하나라도 원문에 포함되면 해당 태그가 붙는다.
TAG_KEYWORDS = {
    "salary": ("급여", "월급"),
    "card": ("카드",),
    "autotransfer": ("자동이체",),
    "first": ("첫거래", "신규고객", "최초"),
    "marketing": ("마케팅",),
    "online": ("비대면", "앱", "인터넷", "모바일"),
}

# 화면 표시용 (체크박스 순서 = 이 순서)
TAG_LABELS = {
    "salary": "급여 이체",
    "card": "카드 사용",
    "autotransfer": "자동이체",
    "first": "첫거래·신규",
    "marketing": "마케팅 동의",
    "online": "비대면(앱·인터넷)",
}

# 공백을 제거한 뒤 이 값과 정확히 같으면 '우대조건 없음'
_NO_CONDITION = {"해당없음", "해당사항없음", "없음", "-"}

# applied_rate()의 판정 결과
STATUS_MAX = "max"          # 모든 조건 충족 → 최고우대금리
STATUS_BASE = "base"        # 일부 미충족이거나 우대금리 없음 → 기본금리
STATUS_UNKNOWN = "unknown"  # 태그를 못 찾았는데 우대금리가 더 높음 → 판단 불가, 기본금리


def extract_tags(spcl_cnd: Optional[str]) -> Set[str]:
    """우대조건 원문 -> 태그 집합. 비어 있거나 '해당없음'이면 빈 set."""
    if not spcl_cnd:
        return set()
    compact = "".join(spcl_cnd.split())  # 줄바꿈/공백 제거
    if not compact or compact in _NO_CONDITION:
        return set()
    return {tag for tag, words in TAG_KEYWORDS.items() if any(w in compact for w in words)}


def parse_checked(values: Optional[Iterable[str]]) -> FrozenSet[str]:
    """쿼리 파라미터 conds를 검증된 태그 집합으로. 'salary,card'와 반복 파라미터 둘 다 허용.

    사용자 입력이므로 알려진 태그만 통과시킨다. (화면에 그대로 출력되지 않게)
    """
    found = set()
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip()
            if part in TAG_LABELS:
                found.add(part)
    return frozenset(found)


def applied_rate(
    base_rate: Decimal, max_rate: Optional[Decimal], product_tags: Set[str], checked: FrozenSet[str]
) -> Tuple[Decimal, str]:
    """(적용 금리, 판정). 상품의 모든 우대조건 태그를 사용자가 체크했을 때만 최고우대금리.

    - 우대금리가 없거나 기본금리보다 높지 않음 → 기본금리
    - 태그가 하나도 없는데 우대금리가 더 높음 → 어떤 조건인지 알 수 없어 보수적으로 기본금리
      (조건을 못 읽었다는 이유로 높은 금리를 약속하면 사용자가 손해를 볼 수 있음)
    - 태그가 전부 체크됨 → 최고우대금리
    - 하나라도 미체크 → 기본금리
    """
    if max_rate is None or max_rate <= base_rate:
        return base_rate, STATUS_BASE
    if not product_tags:
        return base_rate, STATUS_UNKNOWN
    if product_tags <= checked:
        return max_rate, STATUS_MAX
    return base_rate, STATUS_BASE
