from types import SimpleNamespace as NS

from app import db


def item(no, name="상품", status="SALE", date="2026-11-01"):
    return NS(origin_no=no, channel_no=no + 500000, name=name, price=10000, status=status,
              image_url=None, reg_date=date)


def test_set_prices_clears_option_cache(conn):
    a = db.upsert_store(conn, "A", "idA", b"x")
    db.replace_products(conn, a, [item(1)])
    pid = db.query_products(conn)[0][0]["id"]
    db.set_options(conn, pid, "[]")
    db.set_prices(conn, {pid: 5550})
    row = db.get_product(conn, pid)
    assert row["price"] == 5550 and row["options_json"] is None


def test_replace_products_scoped_to_store(conn):
    a = db.upsert_store(conn, "A", "idA", b"x")
    b = db.upsert_store(conn, "B", "idB", b"x")
    db.replace_products(conn, a, [item(1), item(2)])
    db.replace_products(conn, b, [item(3), item(4)])
    db.replace_products(conn, a, [item(5)])
    assert db.query_products(conn, store_id=a)[1] == 1
    assert db.query_products(conn, store_id=b)[1] == 2


def test_query_filters_and_paging(conn):
    s = db.upsert_store(conn, "A", "idA", b"x")
    items = [item(1000 + i, name="캠핑 의자" if i % 10 == 0 else "선반",
                  status="SALE" if i % 2 else "SUSPENSION") for i in range(250)]
    db.replace_products(conn, s, items)
    rows, total = db.query_products(conn, page=3, size=100)
    assert (len(rows), total) == (50, 250)
    assert db.query_products(conn, status="SALE")[1] == 125
    assert db.query_products(conn, q="캠핑")[1] == 25
    rows, total = db.query_products(conn, q="1007")
    assert total == 1 and rows[0]["origin_no"] == 1007


def test_list_stores_masks_client_id(conn):
    db.upsert_store(conn, "A", "abcdefgh1234", b"x")
    stores = db.list_stores(conn)
    assert stores[0]["client_id"] == "••••1234"
    assert "abcdefgh" not in str(stores)
    assert "secret_enc" not in stores[0]
