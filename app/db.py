import sqlite3

from app.config import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS stores(
  id INTEGER PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  client_id TEXT NOT NULL,
  secret_enc BLOB NOT NULL,
  status TEXT DEFAULT 'unknown',
  last_error TEXT,
  last_sync TEXT
);
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  store_id INTEGER NOT NULL REFERENCES stores(id),
  origin_no INTEGER NOT NULL,
  channel_no INTEGER,
  name TEXT,
  price INTEGER,
  status TEXT,
  image_url TEXT,
  reg_date TEXT,
  options_json TEXT,
  UNIQUE(store_id, origin_no)
);
CREATE INDEX IF NOT EXISTS idx_products_store ON products(store_id);
CREATE TABLE IF NOT EXISTS sync_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  store_id INTEGER,
  store_name TEXT NOT NULL,
  kind TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT NOT NULL,
  ok INTEGER NOT NULL,
  count INTEGER,
  error TEXT
);
CREATE INDEX IF NOT EXISTS idx_history_store ON sync_history(store_id);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(data_dir() / "data.db", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def upsert_store(conn, name: str, client_id: str, secret_enc: bytes) -> int:
    with conn:
        conn.execute(
            "INSERT INTO stores(name, client_id, secret_enc) VALUES(?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET client_id=excluded.client_id, secret_enc=excluded.secret_enc",
            (name, client_id, secret_enc),
        )
    return conn.execute("SELECT id FROM stores WHERE name=?", (name,)).fetchone()["id"]


def _mask(client_id: str) -> str:
    return "••••" + client_id[-4:]


def remove_stores_except(conn, names) -> None:
    keep = list(names)
    marks = ",".join("?" * len(keep)) or "NULL"
    with conn:
        conn.execute(f"DELETE FROM products WHERE store_id IN (SELECT id FROM stores WHERE name NOT IN ({marks}))", keep)
        conn.execute(f"DELETE FROM stores WHERE name NOT IN ({marks})", keep)


def list_stores(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT s.id, s.name, s.client_id, s.status, s.last_error, s.last_sync, "
        "(SELECT COUNT(*) FROM products p WHERE p.store_id=s.id) AS product_count, "
        "(SELECT MAX(h.finished_at) FROM sync_history h WHERE h.store_id=s.id) AS last_attempt "
        "FROM stores s ORDER BY s.id"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["client_id"] = _mask(d["client_id"])
        out.append(d)
    return out


def get_store(conn, store_id: int):
    return conn.execute("SELECT * FROM stores WHERE id=?", (store_id,)).fetchone()


def set_store_status(conn, store_id: int, status: str, error=None, synced_at=None) -> None:
    with conn:
        if synced_at is None:
            conn.execute("UPDATE stores SET status=?, last_error=? WHERE id=?", (status, error, store_id))
        else:
            conn.execute("UPDATE stores SET status=?, last_error=?, last_sync=? WHERE id=?",
                         (status, error, synced_at, store_id))


def replace_products(conn, store_id: int, items) -> None:
    with conn:
        conn.execute("DELETE FROM products WHERE store_id=?", (store_id,))
        conn.executemany(
            "INSERT OR REPLACE INTO products(store_id, origin_no, channel_no, name, price, status, image_url, reg_date) "
            "VALUES(?,?,?,?,?,?,?,?)",
            [(store_id, i.origin_no, i.channel_no, i.name, i.price, i.status, i.image_url, i.reg_date) for i in items],
        )


def _where(store_id=None, status=None, q=None):
    where, args = [], []
    if store_id:
        where.append("p.store_id=?"); args.append(store_id)
    if status:
        where.append("p.status=?"); args.append(status)
    if q:
        q = q.strip()
        if q.isdigit():
            where.append("(p.name LIKE ? OR p.origin_no=? OR p.channel_no=?)"); args += [f"%{q}%", int(q), int(q)]
        else:
            where.append("p.name LIKE ?"); args.append(f"%{q}%")
    return (("WHERE " + " AND ".join(where)) if where else ""), args


def query_products(conn, store_id=None, status=None, q=None, page=1, size=100):
    clause, args = _where(store_id, status, q)
    total = conn.execute(f"SELECT COUNT(*) FROM products p {clause}", args).fetchone()[0]
    page, size = max(1, int(page)), max(1, min(500, int(size)))
    rows = conn.execute(
        f"SELECT p.*, s.name AS store_name FROM products p JOIN stores s ON s.id=p.store_id {clause} "
        "ORDER BY p.reg_date DESC, p.id DESC LIMIT ? OFFSET ?",
        args + [size, (page - 1) * size],
    ).fetchall()
    return [dict(r) for r in rows], total


def match_ids(conn, store_id=None, status=None, q=None) -> list[dict]:
    clause, args = _where(store_id, status, q)
    rows = conn.execute(
        f"SELECT p.id, p.store_id, p.origin_no, p.name, p.price, s.name AS store_name FROM products p "
        f"JOIN stores s ON s.id=p.store_id {clause} ORDER BY p.reg_date DESC, p.id DESC", args,
    ).fetchall()
    return [dict(r) for r in rows]


def get_product(conn, product_id: int):
    return conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()


def set_options(conn, product_id: int, options_json: str) -> None:
    with conn:
        conn.execute("UPDATE products SET options_json=? WHERE id=?", (options_json, product_id))


def set_prices(conn, prices: dict[int, int]) -> None:
    """상품 가격을 바꾸고, 옵션 캐시는 버린다 (옵션가 = 판매가 + 추가금이라 다시 받아야 맞음)."""
    with conn:
        conn.executemany("UPDATE products SET price=?, options_json=NULL WHERE id=?",
                         [(p, i) for i, p in prices.items()])


def delete_products(conn, ids) -> None:
    with conn:
        conn.executemany("DELETE FROM products WHERE id=?", [(i,) for i in ids])


def add_history(conn, store_id, store_name, kind, started_at, finished_at, ok, count=None, error=None) -> None:
    with conn:
        conn.execute("INSERT INTO sync_history(store_id, store_name, kind, started_at, finished_at, ok, count, error) "
                     "VALUES(?,?,?,?,?,?,?,?)", (store_id, store_name, kind, started_at, finished_at, int(ok), count, error))
        conn.execute("DELETE FROM sync_history WHERE id <= (SELECT MAX(id) FROM sync_history) - 5000")  # 너무 쌓이지 않게


def list_history(conn, store_id=None, limit=200) -> list[dict]:
    where, args = ("WHERE store_id=?", [store_id]) if store_id else ("", [])
    rows = conn.execute(f"SELECT * FROM sync_history {where} ORDER BY id DESC LIMIT ?", args + [limit]).fetchall()
    return [dict(r, ok=bool(r["ok"])) for r in rows]


def clear_products(conn) -> None:
    with conn:
        conn.execute("DELETE FROM products")
