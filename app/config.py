"""환경변수는 모두 이 모듈에서만 읽는다. 비밀값은 기본값을 두지 않는다."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    finlife_api_key: str
    admin_token: str
    data_bucket: str  # SQLite 파일을 보관할 S3 버킷 (비어 있으면 S3 동기화 안 함)
    db_s3_key: str


def get_settings() -> Settings:
    # import 시점이 아니라 호출 시점에 읽어서, 테스트에서 환경변수를 바꾸기 쉽게 한다.
    return Settings(
        database_url=os.environ.get("DATABASE_URL", "sqlite:///./finrate.db"),
        finlife_api_key=os.environ.get("FINLIFE_API_KEY", ""),
        admin_token=os.environ.get("ADMIN_TOKEN", ""),
        data_bucket=os.environ.get("DATA_BUCKET", ""),
        db_s3_key=os.environ.get("DB_S3_KEY", "finrate.db"),
    )
