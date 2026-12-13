import threading

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.api import create_app
from app.naver import make_client
from app.naver.base import NaverError
from app.sync import SyncManager


KEYS = """store1=무브on
id1=clientid0001
secret1=$2a$04$SECRETSECRET
store2=신솔
id2=clientid0002
secret2=$2a$04$SECRET2
"""


def upload_keys(client, text=KEYS):
    return client.post("/api/keyfile", content=text.encode("utf-8"))


class Counting:
    def __init__(self):
        self.option_calls = 0
        self.fail_delete = set()
        self.fail_price = set()
        self.prices = {}

    def factory(self, store):
        inner = make_client(store)
        outer = self
        class Wrap:
            def list_products(self, p, s): return inner.list_products(p, s)
            def get_options(self, no):
                outer.option_calls += 1
                return inner.get_options(no)
            def delete_product(self, no):
                if no in outer.fail_delete:
                    raise NaverError("auth")
                return inner.delete_product(no)
            def update_price(self, no, price):
                if no in outer.fail_price:
                    raise NaverError("auth")
                outer.prices[no] = price
                return inner.update_price(no, price)
        return Wrap()


@pytest.fixture
def ctx():
    counting = Counting()
    sync = SyncManager(client_factory=counting.factory)
    client = TestClient(create_app(sync=sync, client_factory=counting.factory))
    upload_keys(client)
    return client, sync, counting


def synced(ctx):
    client, sync, counting = ctx
    sync.run_blocking()
    return client, counting


def test_stores_from_key_file(ctx):
    client, _, _ = ctx
    r = client.get("/api/stores")
    assert [s["name"] for s in r.json()] == ["무브on", "신솔"]
    assert "SECRET" not in r.text and "clientid0001" not in r.text


def test_products_query(ctx):
    client, _ = synced(ctx)
    r = client.get("/api/products", params={"size": 50}).json()
    total = sum(s["product_count"] for s in client.get("/api/stores").json())
    assert len(r["items"]) == 50 and r["total"] == total
    it = r["items"][0]
    assert it["status_label"] in ("판매중", "판매중지", "품절", "승인대기") and it["store_name"] and it["options"] is None


def test_options_cached(ctx):
    client, counting = synced(ctx)
    pid = client.get("/api/products", params={"size": 1}).json()["items"][0]["id"]
    a = client.get(f"/api/products/{pid}/options").json()
    b = client.get(f"/api/products/{pid}/options").json()
    assert a == b and len(a) >= 2 and counting.option_calls == 1
    assert client.get("/api/products", params={"size": 1}).json()["items"][0]["options"] == a


def test_delete_partial_failure(ctx):
    client, counting = synced(ctx)
    items = client.get("/api/products", params={"size": 3}).json()["items"]
    counting.fail_delete.add(items[1]["origin_no"])
    r = client.post("/api/products/delete", json={"items": [{k: i[k] for k in ("id", "store_id", "origin_no")} for i in items]}).json()
    assert sorted(r["deleted"]) == sorted([items[0]["id"], items[2]["id"]])
    assert r["failed"] == [{"id": items[1]["id"], "name": items[1]["name"], "error": "API 키 오류"}]
    conn = db.connect()
    assert [db.get_product(conn, i["id"]) is not None for i in items] == [False, True, False]


def test_price_change_updates_naver_and_local(ctx):
    client, counting = synced(ctx)
    items = client.get("/api/products", params={"size": 3}).json()["items"]
    client.get(f"/api/products/{items[0]['id']}/options")
    counting.fail_price.add(items[2]["origin_no"])
    body = {"items": [dict({k: i[k] for k in ("id", "store_id", "origin_no")}, price=12340) for i in items]}
    r = client.post("/api/products/price", json=body).json()
    assert sorted(r["updated"]) == sorted([items[0]["id"], items[1]["id"]])
    assert r["failed"] == [{"id": items[2]["id"], "name": items[2]["name"], "error": "API 키 오류"}]
    assert counting.prices == {items[0]["origin_no"]: 12340, items[1]["origin_no"]: 12340}
    conn = db.connect()
    assert [db.get_product(conn, i["id"])["price"] for i in items] == [12340, 12340, items[2]["price"]]
    assert db.get_product(conn, items[0]["id"])["options_json"] is None  # 옵션가 다시 받기


def test_price_must_be_10won_units(ctx):
    client, counting = synced(ctx)
    it = client.get("/api/products", params={"size": 1}).json()["items"][0]
    for bad in (12345, 0, -100):
        body = {"items": [dict({k: it[k] for k in ("id", "store_id", "origin_no")}, price=bad)]}
        assert client.post("/api/products/price", json=body).status_code == 400
    assert counting.prices == {}


def test_price_rejects_stale_selection(ctx):
    client, counting = synced(ctx)
    it = client.get("/api/products", params={"size": 1}).json()["items"][0]
    body = {"items": [{"id": it["id"], "store_id": it["store_id"], "origin_no": it["origin_no"] + 1, "price": 1000}]}
    r = client.post("/api/products/price", json=body).json()
    assert r["updated"] == [] and "새로고침" in r["failed"][0]["error"] and counting.prices == {}


def test_sync_twice_conflict(ctx):
    client, sync, _ = ctx
    gate = threading.Event()
    sync.client_factory = lambda s: type("S", (), {"list_products": lambda self, p, z: (gate.wait(5), ([], 0))[1]})()
    assert client.post("/api/sync").status_code == 202
    assert client.post("/api/sync").status_code == 409
    assert client.get("/api/sync").json()["running"] is True
    gate.set()


def test_product_ids_returns_every_match_across_pages(ctx):
    client, _ = synced(ctx)
    all_items = client.get("/api/products", params={"size": 500}).json()
    word = all_items["items"][0]["name"].split()[0]
    expected = client.get("/api/products", params={"q": word, "size": 500}).json()["total"]
    r = client.get("/api/products/ids", params={"q": word})
    assert r.status_code == 200
    items = r.json()
    assert len(items) == expected and expected > 0
    assert all(word in i["name"] for i in items)
    assert set(items[0]) >= {"id", "store_id", "origin_no", "name", "price", "store_name"}  # 가격 일괄 수정에 필요
