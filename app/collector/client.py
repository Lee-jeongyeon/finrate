"""금감원 금융상품한눈에 API 클라이언트.

정책: 타임아웃 10초, 일시 오류(네트워크/5xx)는 지수 백오프로 최대 3회 재시도.
최종 실패는 로그만 남기고 다음 페이지로 계속 진행한다. (한 페이지 때문에 전체 수집이 멈추지 않게)
"""
import logging
import time
from typing import Callable, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://finlife.fss.or.kr/finlifeapi"
ENDPOINTS = {"deposit": "depositProductsSearch.json", "saving": "savingProductsSearch.json"}
TIMEOUT_SEC = 10
MAX_RETRIES = 3
BACKOFF_BASE_SEC = 1  # 1초, 2초, 4초
SUCCESS_CODE = "000"


class ApiError(Exception):
    """재시도해도 소용없는 API 오류(예: 인증키 오류)."""


class FinlifeClient:
    def __init__(self, api_key: str, http=None, sleep: Callable[[float], None] = time.sleep):
        self._api_key = api_key
        self._http = http or requests
        self._sleep = sleep  # 테스트에서 실제로 기다리지 않도록 주입

    def _mask(self, text: str) -> str:
        # requests 예외 메시지에는 auth가 포함된 URL이 들어올 수 있어 로그 전에 가린다.
        return text.replace(self._api_key, "***") if self._api_key else text

    def _get_page(self, product_type: str, page: int) -> Optional[dict]:
        url = f"{BASE_URL}/{ENDPOINTS[product_type]}"
        params = {"auth": self._api_key, "topFinGrpNo": "020000", "pageNo": page}
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._http.get(url, params=params, timeout=TIMEOUT_SEC)
                resp.raise_for_status()
                result = resp.json()["result"]
                if result.get("err_cd") != SUCCESS_CODE:
                    # 인증키 오류 등은 재시도해도 같으므로 바로 포기
                    raise ApiError(f"err_cd={result.get('err_cd')} {result.get('err_msg')}")
                return result
            except ApiError as exc:
                logger.error("%s page %s API 오류: %s", product_type, page, exc)
                return None
            except (requests.RequestException, KeyError, ValueError) as exc:
                if attempt == MAX_RETRIES:
                    logger.error("%s page %s 최종 실패: %s", product_type, page, self._mask(str(exc)))
                    return None
                wait = BACKOFF_BASE_SEC * (2 ** attempt)
                logger.warning("%s page %s 재시도 %d/%d (%ss 후): %s", product_type, page,
                               attempt + 1, MAX_RETRIES, wait, self._mask(str(exc)))
                self._sleep(wait)
        return None

    def fetch_all(self, product_type: str) -> Tuple[List[Dict], List[Dict]]:
        """모든 페이지의 (baseList, optionList)를 반환. 실패한 페이지는 건너뛴다."""
        first = self._get_page(product_type, 1)
        if first is None:
            return [], []  # 1페이지가 실패하면 총 페이지 수를 알 수 없다.
        bases = list(first.get("baseList") or [])
        options = list(first.get("optionList") or [])
        for page in range(2, int(first.get("max_page_no") or 1) + 1):
            result = self._get_page(product_type, page)
            if result is None:
                continue
            bases += result.get("baseList") or []
            options += result.get("optionList") or []
        return bases, options
