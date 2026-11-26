from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

from app.models import Base


def make_engine(database_url: str):
    if database_url.startswith("sqlite"):
        # FastAPI는 요청을 다른 스레드에서 처리하므로 SQLite 스레드 검사를 끈다.
        kwargs = {"connect_args": {"check_same_thread": False}}
        if database_url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool  # 인메모리 DB는 커넥션을 공유해야 데이터가 유지된다.
        else:
            # 파일 DB는 커넥션을 붙잡지 않는다. S3에서 받은 새 파일로 교체(os.replace)할 때
            # 열려 있는 커넥션이 옛 파일을 계속 보는 문제를 막기 위함.
            kwargs["poolclass"] = NullPool
        return create_engine(database_url, future=True, **kwargs)
    return create_engine(database_url, future=True, pool_pre_ping=True)


def init_db(engine) -> None:
    # MVP라 마이그레이션 도구 없이 앱 시작 시 테이블을 만든다. (이미 있으면 건너뜀)
    Base.metadata.create_all(engine)


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)
