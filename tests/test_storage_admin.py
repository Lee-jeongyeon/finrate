import json

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from mangum import Mangum

from app.collector.runner import run_collection
from app.main import create_app
from app.storage import S3DbSync


# ---------- 가짜 S3 ----------
class FakeS3:
    def __init__(self):
        self.objects = {}  # key -> bytes
        self.calls = []
        self.fail_head = None

    def _etag(self, key):
        return f'"{hash(self.objects[key]) & 0xffffffff:x}"'

    def head_object(self, Bucket, Key):
        self.calls.append("head")
        if self.fail_head:
            raise ClientError({"Error": {"Code": self.fail_head}}, "HeadObject")
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ETag": self._etag(Key)}

    def download_file(self, Bucket, Key, Filename):
        self.calls.append("download")
        with open(Filename, "wb") as f:
            f.write(self.objects[Key])

    def upload_file(self, Filename, Bucket, Key):
        self.calls.append("upload")
        with open(Filename, "rb") as f:
            self.objects[Key] = f.read()


@pytest.fixture
def s3():
    return FakeS3()


def make_sync(s3, tmp_path, clock):
    return S3DbSync("bkt", "finrate.db", str(tmp_path / "finrate.db"), s3, ttl_sec=60, clock=clock)


def test_refresh_downloads_when_remote_exists(s3, tmp_path):
    s3.objects["finrate.db"] = b"v1"
    sync = make_sync(s3, tmp_path, lambda: 0)
    assert sync.refresh(force=True) is True
    assert (tmp_path / "finrate.db").read_bytes() == b"v1"


def test_refresh_does_nothing_when_remote_missing(s3, tmp_path):
    sync = make_sync(s3, tmp_path, lambda: 0)
    assert sync.refresh(force=True) is False
    assert not (tmp_path / "finrate.db").exists()


def test_refresh_respects_ttl_and_detects_change(s3, tmp_path):
    now = [0]
    s3.objects["finrate.db"] = b"v1"
    sync = make_sync(s3, tmp_path, lambda: now[0])
    sync.refresh(force=True)
    s3.objects["finrate.db"] = b"v2-new"
    now[0] = 30
    assert sync.refresh() is False                     # ttl 안: S3를 호출하지 않음
    assert s3.calls.count("head") == 1
    now[0] = 61
    assert sync.refresh() is True                      # ttl 지남 + ETag 변경: 다시 받음
    assert (tmp_path / "finrate.db").read_bytes() == b"v2-new"
    now[0] = 130
    assert sync.refresh() is False                     # ETag 같음: 다운로드 안 함
    assert s3.calls.count("download") == 2  # v1, v2 두 번뿐 (세 번째 확인에서는 늘지 않음)


def test_refresh_failure_non_strict_keeps_local_file(s3, tmp_path):
    (tmp_path / "finrate.db").write_bytes(b"local")
    s3.fail_head = "AccessDenied"
    sync = make_sync(s3, tmp_path, lambda: 0)
    assert sync.refresh(force=True) is False
    assert (tmp_path / "finrate.db").read_bytes() == b"local"


def test_refresh_failure_strict_raises(s3, tmp_path):
    s3.fail_head = "AccessDenied"
    with pytest.raises(ClientError):
        make_sync(s3, tmp_path, lambda: 0).refresh(force=True, strict=True)


# ---------- 수집 실행기 ----------
class DummySession:
    def __enter__(self): return self
    def __exit__(self, *a): return False


class RecordingSync:
    def __init__(self, order): self.order = order
    def refresh(self, force=False, strict=False): self.order.append(("refresh", force, strict))
    def upload(self): self.order.append("upload")


def test_runner_order_refresh_collect_upload(monkeypatch):
    order = []
    monkeypatch.setattr("app.collector.runner.collect", lambda s, c: order.append("collect") or {"deposit": {"snapshots": 3}})
    run_collection(DummySession, sync=RecordingSync(order), client=object())
    assert order == [("refresh", True, True), "collect", "upload"]


def test_runner_skips_upload_when_nothing_saved(monkeypatch):
    order = []
    monkeypatch.setattr("app.collector.runner.collect", lambda s, c: {"deposit": {"snapshots": 0}, "saving": {"snapshots": 0}})
    run_collection(DummySession, sync=RecordingSync(order), client=object())
    assert "upload" not in order


def test_runner_requires_api_key(monkeypatch):
    monkeypatch.delenv("FINLIFE_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        run_collection(DummySession)


# ---------- /admin/collect ----------
@pytest.fixture
def admin_app(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
    called = []
    app = create_app("sqlite://", collect_fn=lambda: called.append(1) or {"deposit": {"snapshots": 1}})
    return TestClient(app), called


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Token": "wrong"}, {"X-Admin-Token": ""}])
def test_admin_collect_rejects_bad_token(admin_app, headers):
    client, called = admin_app
    assert client.post("/admin/collect", headers=headers).status_code == 401
    assert called == []


def test_admin_collect_accepts_valid_token(admin_app):
    client, called = admin_app
    r = client.post("/admin/collect", headers={"X-Admin-Token": "s3cret-token"})
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert called == [1]


def test_admin_collect_rejects_everything_when_token_not_configured(monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    client = TestClient(create_app("sqlite://", collect_fn=lambda: {}))
    assert client.post("/admin/collect", headers={"X-Admin-Token": ""}).status_code == 401
    assert client.post("/admin/collect", headers={"X-Admin-Token": "anything"}).status_code == 401


def test_admin_collect_failure_returns_500_without_details(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "t")
    def boom(): raise RuntimeError("secret internals")
    r = TestClient(create_app("sqlite://", collect_fn=boom)).post("/admin/collect", headers={"X-Admin-Token": "t"})
    assert r.status_code == 500 and "secret" not in r.text


# ---------- Lambda(API Gateway HTTP API v2 이벤트) ----------
def apigw_event(path, method="GET", query=""):
    return {
        "version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": query,
        "headers": {"host": "x.execute-api.ap-northeast-2.amazonaws.com"},
        "requestContext": {"http": {"method": method, "path": path, "sourceIp": "1.2.3.4",
                                    "protocol": "HTTP/1.1", "userAgent": "t"},
                           "stage": "$default"},
        "isBase64Encoded": False,
    }


def test_lambda_event_health_returns_200():
    handler = Mangum(create_app("sqlite://"), lifespan="off")
    resp = handler(apigw_event("/health"), None)
    assert resp["statusCode"] == 200
    assert json.loads(resp["body"]) == {"status": "ok", "last_snapshot_date": None}


def test_lambda_event_index_renders_html():
    handler = Mangum(create_app("sqlite://"), lifespan="off")
    resp = handler(apigw_event("/", query="amount=abc"), None)
    assert resp["statusCode"] == 200 and "숫자로만" in resp["body"]
