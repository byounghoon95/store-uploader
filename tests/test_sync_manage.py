from fastapi.testclient import TestClient

from app import db
from app.api import create_app
from app.naver.base import NaverError
from app.sync import SyncManager
from tests.test_api import upload_keys


def app_client():
    c = TestClient(create_app())
    upload_keys(c)
    stores = {s["name"]: s["id"] for s in c.get("/api/stores").json()}
    return c, stores


def test_sync_only_selected_store():
    c, stores = app_client()
    SyncManager().run_blocking(store_ids=[stores["신솔"]])
    listed = {s["name"]: s for s in c.get("/api/stores").json()}
    assert listed["신솔"]["product_count"] > 0 and listed["신솔"]["last_sync"]
    assert listed["무브on"]["product_count"] == 0 and listed["무브on"]["last_sync"] is None


def test_sync_endpoint_accepts_store_ids_and_rejects_unknown():
    c, stores = app_client()
    assert c.post("/api/sync", json={"store_ids": [999]}).status_code == 400
    assert c.post("/api/sync", json={"store_ids": [stores["무브on"]]}).status_code == 202
    for _ in range(200):
        if not c.get("/api/sync").json()["running"]:
            break
    st = c.get("/api/sync").json()
    assert st["total"] == 1 and [e["store"] for e in st["log"]] == ["무브on"]


def test_history_records_every_attempt():
    c, stores = app_client()
    def factory(store):
        if store["name"] == "무브on":
            raise NaverError("ip")
        from app.naver import make_client
        return make_client(store)
    m = SyncManager(client_factory=factory)
    m.run_blocking()
    m.run_blocking(store_ids=[stores["신솔"]])
    h = c.get("/api/sync/history").json()
    assert [(r["store_name"], r["ok"], r["kind"]) for r in h] == [
        ("신솔", True, "선택"), ("신솔", True, "전체"), ("무브on", False, "전체")]
    assert h[0]["count"] > 0 and h[2]["error"] and h[0]["started_at"] and h[0]["finished_at"]
    only = c.get("/api/sync/history", params={"store_id": stores["무브on"]}).json()
    assert [r["store_name"] for r in only] == ["무브on"]
    s = {x["name"]: x for x in c.get("/api/stores").json()}
    assert s["무브on"]["last_attempt"] and s["무브on"]["last_sync"] is None  # 시도는 했지만 성공한 적 없음
