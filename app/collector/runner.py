import logging
from typing import Dict, Optional

from app.collector.client import FinlifeClient
from app.collector.service import collect
from app.config import get_settings

logger = logging.getLogger(__name__)


def run_collection(session_factory, sync=None, client: Optional[FinlifeClient] = None) -> Dict[str, Dict[str, int]]:
    """수집 1회 실행. S3 동기화가 있으면 '최신본 받기 → 수집 → 업로드' 순서로 처리."""
    if client is None:
        key = get_settings().finlife_api_key
        if not key:
            raise RuntimeError("FINLIFE_API_KEY가 설정되지 않았습니다.")
        client = FinlifeClient(key)
    if sync:
        sync.refresh(force=True, strict=True)
    with session_factory() as session:
        summary = collect(session, client)
    # 아무것도 저장하지 못한 실행은 업로드하지 않는다. (정상 데이터를 빈 DB로 덮어쓰지 않기 위해)
    if sync and any(v["snapshots"] > 0 for v in summary.values()):
        sync.upload()
    return summary
