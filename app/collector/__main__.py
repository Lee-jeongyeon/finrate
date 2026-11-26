"""로컬/배치 1회 수집: python -m app.collector"""
import logging
import sys

from app.collector.client import FinlifeClient
from app.collector.service import collect
from app.config import get_settings
from app.db import init_db, make_engine, make_session_factory

logger = logging.getLogger("finrate.collect")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    if not settings.finlife_api_key:
        logger.error("FINLIFE_API_KEY 환경변수가 설정되지 않았습니다.")
        return 1
    engine = make_engine(settings.database_url)
    init_db(engine)
    with make_session_factory(engine)() as session:
        summary = collect(session, FinlifeClient(settings.finlife_api_key))
    ok = all(v["snapshots"] > 0 for v in summary.values())
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
