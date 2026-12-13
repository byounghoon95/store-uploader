import threading
import time
from types import SimpleNamespace as NS

from app import db

from app.naver.base import NaverError
from tests.fake_naver import FakeNaverClient
from app.sync import SyncManager


def item(no):
    return NS(origin_no=no, channel_no=no, name="old", price=1, status="SALE", image_url=None, reg_date="2026-01-01")


def stores(conn, names):
    return [db.upsert_store(conn, n, "id" + n, b"x") for n in names]


def test_sync_all_stores(conn):
    ids = stores(conn, ["A", "B", "C"])
    m = SyncManager(page_size=100)
    m.run_blocking()
    for sid, n in zip(ids, "ABC"):
        assert db.query_products(conn, store_id=sid)[1] == FakeNaverClient(n).list_products(1, 1)[1]
    st = m.status()
    assert not st["running"] and st["done"] == st["total"] == 3
    assert all(e["ok"] for e in st["log"]) and len(st["log"]) == 3
    assert all(s["status"] == "ok" and s["last_sync"] for s in db.list_stores(conn))


class FailsOnPage2:
    def list_products(self, page, size):
        if page == 2:
            raise NaverError("ip")
        return [item(i) for i in range(size)], size * 3


def test_failed_store_keeps_old_products(conn):
    a, b = stores(conn, ["A", "B"])
    db.replace_products(conn, a, [item(1), item(2)])
    real_fake = FakeNaverClient("B")
    m = SyncManager(client_factory=lambda s: FailsOnPage2() if s["name"] == "A" else real_fake, page_size=10)
    m.run_blocking()
    assert db.query_products(conn, store_id=a)[1] == 2
    sa = [s for s in db.list_stores(conn) if s["id"] == a][0]
    assert sa["status"] == "error" and "IP" in sa["last_error"]
    assert db.query_products(conn, store_id=b)[1] > 0
    log = {e["store"]: e for e in m.status()["log"]}
    assert log["A"]["ok"] is False and log["B"]["ok"] is True


def test_start_twice_returns_false(conn):
    stores(conn, ["A"])
    gate = threading.Event()
    class Slow:
        def list_products(self, page, size):
            gate.wait(5)
            return [], 0
    m = SyncManager(client_factory=lambda s: Slow())
    assert m.start() is True
    assert m.start() is False
    gate.set()
    for _ in range(100):
        if not m.status()["running"]:
            break
        time.sleep(0.02)
    assert m.status()["running"] is False


class ThreePages:
    def list_products(self, page, size):
        return [item(page * 100 + i) for i in range(size)], size * 3


def test_rests_between_pages_not_after_last(conn):
    stores(conn, ["A"])
    sleeps = []
    m = SyncManager(client_factory=lambda s: ThreePages(), page_size=10, page_delay=0.5, sleep=sleeps.append)
    m.run_blocking()
    assert sleeps == [0.5, 0.5]  # 1→2, 2→3 페이지 사이에만 쉼
    assert m.status()["log"][0]["count"] == 30


def test_default_page_delay_is_half_second():
    assert SyncManager().page_delay == 0.5
