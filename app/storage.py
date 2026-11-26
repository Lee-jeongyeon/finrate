"""S3에 SQLite 파일을 보관하고 Lambda의 /tmp와 동기화한다.

Lambda는 실행 환경이 사라지면 파일도 사라지므로 DB 파일의 원본은 S3에 둔다.
- 읽기(웹): 일정 시간(ttl)마다 ETag를 비교해 바뀌었을 때만 내려받는다.
  (매일 수집된 새 데이터를 따뜻한 Lambda도 곧 보게 하기 위함)
- 쓰기(수집): 수집 직전에 최신본을 받고, 끝나면 업로드한다.
"""
import logging
import os
import time
from functools import lru_cache
from typing import Optional

from botocore.exceptions import ClientError
from sqlalchemy.engine import make_url

from app.config import get_settings

logger = logging.getLogger(__name__)
_MISSING_CODES = {"404", "NoSuchKey", "NotFound"}


class S3DbSync:
    def __init__(self, bucket: str, key: str, local_path: str, client, ttl_sec: int = 60, clock=time.monotonic):
        self.bucket, self.key, self.local_path = bucket, key, local_path
        self._s3, self._ttl, self._clock = client, ttl_sec, clock
        self._etag: Optional[str] = None
        self._last_check: Optional[float] = None

    def _remote_etag(self) -> Optional[str]:
        try:
            return self._s3.head_object(Bucket=self.bucket, Key=self.key)["ETag"]
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in _MISSING_CODES:
                return None  # 아직 한 번도 업로드된 적 없음
            raise

    def refresh(self, force: bool = False, strict: bool = False) -> bool:
        """원격이 더 새로우면 내려받는다. 내려받았으면 True.

        strict=False(웹): 실패해도 기존 로컬 파일로 계속 서비스한다.
        strict=True(수집): 최신본을 못 받으면 예외. 오래된 파일 위에 쓰고 업로드해
        S3의 최신 데이터를 덮어쓰는 사고를 막는다.
        """
        now = self._clock()
        if not force and self._last_check is not None and now - self._last_check < self._ttl:
            return False
        try:
            etag = self._remote_etag()
            self._last_check = now
            if etag is None or (etag == self._etag and os.path.exists(self.local_path)):
                return False
            os.makedirs(os.path.dirname(self.local_path) or ".", exist_ok=True)
            tmp = self.local_path + ".download"
            self._s3.download_file(self.bucket, self.key, tmp)
            os.replace(tmp, self.local_path)  # 원자적 교체: 읽는 도중 반쪽 파일이 보이지 않게
            self._etag = etag
            logger.info("S3에서 DB를 내려받았습니다 (%s)", self.key)
            return True
        except Exception:
            if strict:
                raise
            logger.exception("S3 DB 갱신 실패. 기존 로컬 파일로 계속합니다.")
            return False

    def upload(self) -> None:
        self._s3.upload_file(self.local_path, self.bucket, self.key)
        self._etag = self._remote_etag()
        self._last_check = self._clock()
        logger.info("S3로 DB를 업로드했습니다 (%s)", self.key)


@lru_cache(maxsize=1)
def get_sync() -> Optional[S3DbSync]:
    """DATA_BUCKET이 설정되고 SQLite 파일 DB일 때만 동기화 객체를 만든다."""
    settings = get_settings()
    if not settings.data_bucket:
        return None
    url = make_url(settings.database_url)
    if not url.drivername.startswith("sqlite") or not url.database or url.database == ":memory:":
        return None
    import boto3  # 지연 import: 로컬/테스트에서 S3를 안 쓰면 불필요

    return S3DbSync(settings.data_bucket, settings.db_s3_key, url.database, boto3.client("s3"))
