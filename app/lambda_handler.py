"""AWS Lambda 진입점.

handler          : API Gateway(HTTP API) 요청 → FastAPI (Mangum 어댑터)
collect_handler  : EventBridge가 매일 06:00 KST에 호출하는 수집 배치
"""
import logging

from mangum import Mangum

from app.collector.runner import run_collection
from app.main import app
from app.storage import get_sync

logging.getLogger().setLevel(logging.INFO)  # Lambda 기본 로거는 WARNING이라 INFO가 안 보인다

_sync = get_sync()
if _sync:
    _sync.refresh(force=True)  # 콜드 스타트 시 최신 DB를 받아 둔다

# lifespan="off": 시작 시 초기화는 create_app()에서 이미 끝났다.
_asgi = Mangum(app, lifespan="off")


def handler(event, context):
    if _sync:
        _sync.refresh()  # ttl(60초)이 지났을 때만 S3 ETag를 확인
    return _asgi(event, context)


def collect_handler(event, context):
    summary = run_collection(app.state.session_factory, sync=_sync)
    logging.getLogger(__name__).info("수집 결과: %s", summary)
    return summary
