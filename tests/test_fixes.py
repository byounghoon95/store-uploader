from fastapi.testclient import TestClient

from app import crypto, db
from app.api import create_app
from app.naver import make_client
from app.sync import SyncManager
from tests.test_api import upload_keys


def app_with(token=None, factory=make_client):
    c = TestClient(create_app(sync=SyncManager(client_factory=factory), client_factory=factory, token=token))
    return c


# Finding 1: 다른 웹사이트가 로컬 API를 조작하지 못하게
def test_api_requires_token():
    c = app_with(token="T0K")
    assert c.post("/api/products/delete", json={"items": []}).status_code == 403
    assert c.post("/api/products/price", content='{"items":[]}').status_code == 403
    assert c.get("/api/stores").status_code == 403
    assert c.get("/api/stores", headers={"X-App-Token": "T0K", "Host": "127.0.0.1:5000"}).status_code == 200
    assert c.get("/").status_code == 200  # 화면 파일은 토큰 없이


def test_api_rejects_foreign_host():
    c = app_with(token="T0K")
    r = c.get("/api/stores", headers={"X-App-Token": "T0K", "Host": "evil.example:80"})
    assert r.status_code == 403


# Finding 2: 동기화 후 남은 옛 선택으로 다른 상품이 지워지지 않게
def test_delete_requires_matching_origin_no():
    c = app_with()
    upload_keys(c)
    SyncManager().run_blocking()
    items = c.get("/api/products", params={"size": 2}).json()["items"]
    stale = {"id": items[0]["id"], "store_id": items[0]["store_id"], "origin_no": items[0]["origin_no"] + 1}
    good = {k: items[1][k] for k in ("id", "store_id", "origin_no")}
    r = c.post("/api/products/delete", json={"items": [stale, good]}).json()
    assert r["deleted"] == [items[1]["id"]]
    assert r["failed"][0]["id"] == items[0]["id"] and "새로고침" in r["failed"][0]["error"]
    conn = db.connect()
    assert db.get_product(conn, items[0]["id"]) is not None


def test_product_ids_never_reused(conn):
    from types import SimpleNamespace as NS
    s = db.upsert_store(conn, "A", "id", b"x")
    mk = lambda n: NS(origin_no=n, channel_no=n, name="x", price=1, status="SALE", image_url=None, reg_date="2026-01-01")
    db.replace_products(conn, s, [mk(1), mk(2)])
    old_ids = {r["id"] for r in db.query_products(conn)[0]}
    db.replace_products(conn, s, [mk(3), mk(4)])
    new_ids = {r["id"] for r in db.query_products(conn)[0]}
    assert not (old_ids & new_ids)


# Finding 3: 실제 모드 클라이언트를 스토어별로 재사용 (토큰 재발급 폭주 방지)
def test_real_client_cached_per_store(monkeypatch):
    import app.naver as naver
    from app.naver.real import RealNaverClient
    monkeypatch.setattr(naver, "_build", naver._real_build)
    store = {"id": 1, "name": "A", "client_id": "cid", "secret_enc": crypto.protect("$2a$04$abcdefghijklmnopqrstuv")}
    assert isinstance(make_client(store), RealNaverClient)  # 만들기만 하고 호출은 안 함
    assert make_client(store) is make_client(store)
    store2 = dict(store, secret_enc=crypto.protect("$2a$04$zzzzzzzzzzzzzzzzzzzzzz"))
    assert make_client(store2) is not make_client(store)


# Finding 4: 네이버 오류가 아닌 예외도 스토어별 실패로 처리
def test_delete_survives_client_build_error():
    def factory(store):
        if store["name"] == "신솔":
            raise OSError("DPAPI")
        return make_client(store)
    c = app_with(factory=factory)
    upload_keys(c)
    SyncManager(client_factory=factory).run_blocking()
    stores = {s["name"]: s["id"] for s in c.get("/api/stores").json()}
    a = c.get("/api/products", params={"store_id": stores["무브on"], "size": 1}).json()["items"][0]
    b_items = c.get("/api/products", params={"store_id": stores["신솔"], "size": 1}).json()["items"]
    conn = db.connect()
    db.replace_products(conn, stores["신솔"], [__import__("types").SimpleNamespace(
        origin_no=5, channel_no=5, name="b", price=1, status="SALE", image_url=None, reg_date="2026-01-01")])
    b = c.get("/api/products", params={"store_id": stores["신솔"]}).json()["items"][0]
    pick = lambda p: {k: p[k] for k in ("id", "store_id", "origin_no")}
    r = c.post("/api/products/delete", json={"items": [pick(a), pick(b)]})
    assert r.status_code == 200
    body = r.json()
    assert body["deleted"] == [a["id"]] and body["failed"][0]["id"] == b["id"]
    assert c.get(f"/api/products/{b['id']}/options").status_code == 502
