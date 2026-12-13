import threading
import time
from datetime import datetime

from app import db
from app.naver import make_client
from app.naver.base import NaverError

MAX_PAGES = 1000  # 안전장치: 응답이 이상해도 무한 반복하지 않게
PAGE_DELAY = 0.5  # 페이지 요청 사이 쉬는 시간(초): 네이버 호출 제한(429) 예방


def _sleep(seconds: float) -> None:  # 테스트에서 바꿔 끼움
    time.sleep(seconds)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class SyncManager:
    def __init__(self, conn_factory=db.connect, client_factory=None, page_size: int = 100,
                 page_delay: float = PAGE_DELAY, sleep=None):
        self.conn_factory = conn_factory
        self.client_factory = client_factory or make_client
        self.page_size = page_size
        self.page_delay = page_delay
        self.sleep = sleep or (lambda s: _sleep(s))
        self._lock = threading.Lock()
        self._state = {"running": False, "done": 0, "total": 0, "current": None, "log": []}

    def status(self) -> dict:
        with self._lock:
            s = dict(self._state)
            s["log"] = list(self._state["log"])
            return s

    def start(self, store_ids=None) -> bool:
        """store_ids가 없으면 전체, 있으면 그 스토어만."""
        with self._lock:
            if self._state["running"]:
                return False
            self._state = {"running": True, "done": 0, "total": 0, "current": None, "log": []}
        threading.Thread(target=self._run, args=(store_ids,), daemon=True).start()
        return True

    def run_blocking(self, store_ids=None) -> None:
        with self._lock:
            self._state = {"running": True, "done": 0, "total": 0, "current": None, "log": []}
        self._run(store_ids)

    def _set(self, **kw):
        with self._lock:
            self._state.update(kw)

    def _log(self, entry: dict):
        with self._lock:
            self._state["log"].insert(0, entry)
            self._state["done"] += 1

    def _fetch_all(self, client):
        items, page = [], 1
        while page <= MAX_PAGES:
            batch, total = client.list_products(page, self.page_size)
            items += batch
            if not batch or len(items) >= total:
                break
            page += 1
            if self.page_delay:
                self.sleep(self.page_delay)
        return items

    def _run(self, store_ids=None) -> None:
        conn = self.conn_factory()
        kind = "전체" if store_ids is None else "선택"
        try:
            stores = conn.execute("SELECT * FROM stores ORDER BY id").fetchall()
            if store_ids is not None:
                wanted = set(store_ids)
                stores = [s for s in stores if s["id"] in wanted]
            self._set(total=len(stores))
            for store in stores:
                self._set(current=store["name"])
                started = _now()
                try:
                    items = self._fetch_all(self.client_factory(store))
                    db.replace_products(conn, store["id"], items)
                    db.set_store_status(conn, store["id"], "ok", synced_at=_now())
                    db.add_history(conn, store["id"], store["name"], kind, started, _now(), True, count=len(items))
                    self._log({"store": store["name"], "ok": True, "count": len(items), "error": None})
                except Exception as e:  # 한 스토어 실패가 전체를 멈추지 않게
                    msg = e.korean() if isinstance(e, NaverError) else f"오류: {e.__class__.__name__}"
                    db.set_store_status(conn, store["id"], "error", error=msg)
                    db.add_history(conn, store["id"], store["name"], kind, started, _now(), False, error=msg)
                    self._log({"store": store["name"], "ok": False, "count": None, "error": msg})
        finally:
            conn.close()
            self._set(running=False, current=None)
