import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import db, keys_file
from app.naver import make_client
from app.naver.base import NaverError, status_label
from app.sync import SyncManager


def web_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "app" / "web"
    return Path(__file__).parent / "web"


class DeleteItem(BaseModel):
    id: int
    store_id: int
    origin_no: int


class DeleteBody(BaseModel):
    items: list[DeleteItem]


def downloads_dir() -> Path:
    d = Path(os.environ.get("STORE_MANAGER_DOWNLOADS") or Path.home() / "Downloads")
    d.mkdir(parents=True, exist_ok=True)
    return d


def open_folder(path: Path) -> None:
    if os.environ.get("STORE_MANAGER_DOWNLOADS"):  # 테스트에서는 탐색기를 띄우지 않음
        return
    try:
        subprocess.Popen(["explorer", "/select,", str(path)])
    except OSError:
        pass


def _error_text(e: Exception) -> str:
    return e.korean() if isinstance(e, NaverError) else f"오류: {e.__class__.__name__}"


class SyncBody(BaseModel):
    store_ids: list[int] | None = None


class PriceItem(DeleteItem):
    price: int


class PriceBody(BaseModel):
    items: list[PriceItem]


def _product_out(row: dict) -> dict:
    return {
        "id": row["id"], "store_id": row["store_id"], "store_name": row.get("store_name"),
        "origin_no": row["origin_no"], "channel_no": row["channel_no"], "name": row["name"],
        "price": row["price"], "status": row["status"], "status_label": status_label(row["status"]),
        "image_url": row["image_url"], "reg_date": row["reg_date"],
        "options": json.loads(row["options_json"]) if row.get("options_json") else None,
    }


def create_app(sync: SyncManager | None = None, client_factory=make_client,
               token: str | None = None) -> FastAPI:
    app = FastAPI(title="Store Manager")

    if token:
        @app.middleware("http")
        async def guard(request: Request, call_next):
            # 다른 웹사이트가 이 로컬 API를 부르지 못하게: 실행할 때 만든 토큰 + 주소 확인
            if request.url.path.startswith("/api/"):
                host = request.headers.get("host", "").split(":")[0]
                if host not in ("127.0.0.1", "localhost") or request.headers.get("x-app-token") != token:
                    return JSONResponse({"detail": "허용되지 않은 요청"}, status_code=403)
            return await call_next(request)
    sync = sync or SyncManager(client_factory=client_factory)

    def conn():
        return db.connect()

    @app.get("/api/stores")
    def stores():
        c = conn()
        try:
            return db.list_stores(c)
        finally:
            c.close()

    @app.get("/api/products")
    def products(store_id: int | None = None, status: str | None = None, q: str | None = None,
                 page: int = 1, size: int = 100):
        c = conn()
        try:
            rows, total = db.query_products(c, store_id=store_id, status=status or None, q=q or None,
                                            page=page, size=size)
            return {"items": [_product_out(r) for r in rows], "total": total}
        finally:
            c.close()

    @app.get("/api/products/ids")
    def product_ids(store_id: int | None = None, status: str | None = None, q: str | None = None):
        c = conn()
        try:
            return db.match_ids(c, store_id=store_id, status=status or None, q=q or None)
        finally:
            c.close()

    @app.get("/api/products/{product_id}/options")
    def options(product_id: int):
        c = conn()
        try:
            row = db.get_product(c, product_id)
            if row is None:
                raise HTTPException(404, "상품이 없어요")
            if row["options_json"]:
                return json.loads(row["options_json"])
            store = db.get_store(c, row["store_id"])
            try:
                opts = client_factory(store).get_options(row["origin_no"])
            except Exception as e:
                raise HTTPException(502, _error_text(e))
            out = [{"name": o.name, "price": o.price, "image_url": o.image_url} for o in opts]
            db.set_options(c, product_id, json.dumps(out, ensure_ascii=False))
            return out
        finally:
            c.close()

    def run_per_store(c, items, action):
        """선택이 지금 목록과 맞는지 확인한 뒤, 스토어별로 네이버에 action(client, row, item)을 실행한다."""
        by_store = defaultdict(list)
        done, failed = [], []
        for it in items:
            row = db.get_product(c, it.id)
            if row is None or row["store_id"] != it.store_id or row["origin_no"] != it.origin_no:
                failed.append({"id": it.id, "name": row["name"] if row else "",
                               "error": "목록이 바뀌었어요 — 새로고침 후 다시 선택하세요"})
            else:
                by_store[row["store_id"]].append((row, it))
        for store_id, pairs in by_store.items():
            try:
                client = client_factory(db.get_store(c, store_id))
            except Exception as e:
                failed += [{"id": r["id"], "name": r["name"], "error": _error_text(e)} for r, _ in pairs]
                continue
            for row, it in pairs:
                try:
                    action(client, row, it)
                    done.append(row["id"])
                except NaverError as e:
                    if e.kind == "notfound" and action is do_delete:
                        done.append(row["id"])
                    else:
                        failed.append({"id": row["id"], "name": row["name"], "error": e.korean()})
                except Exception as e:
                    failed.append({"id": row["id"], "name": row["name"], "error": _error_text(e)})
        return done, failed

    def do_delete(client, row, it):
        client.delete_product(row["origin_no"])

    def do_price(client, row, it):
        client.update_price(row["origin_no"], it.price)

    @app.post("/api/products/delete")
    def delete(body: DeleteBody):
        c = conn()
        try:
            deleted, failed = run_per_store(c, body.items, do_delete)
            db.delete_products(c, deleted)
            return {"deleted": deleted, "failed": failed}
        finally:
            c.close()

    @app.post("/api/products/price")
    def change_price(body: PriceBody):
        bad = [it for it in body.items if it.price < 10 or it.price % 10]
        if bad:
            raise HTTPException(400, "가격은 10원 이상, 10원 단위여야 해요")
        c = conn()
        try:
            updated, failed = run_per_store(c, body.items, do_price)
            want = {it.id: it.price for it in body.items}
            db.set_prices(c, {i: want[i] for i in updated})
            return {"updated": updated, "failed": failed}
        finally:
            c.close()

    @app.post("/api/sync")
    def start_sync(body: SyncBody | None = None):
        ids = body.store_ids if body else None
        if ids is not None:
            c = conn()
            try:
                known = {r["id"] for r in c.execute("SELECT id FROM stores").fetchall()}
            finally:
                c.close()
            if not ids or not set(ids) <= known:
                raise HTTPException(400, "동기화할 스토어를 다시 선택하세요")
        if not sync.start(ids):
            raise HTTPException(409, "이미 동기화 중이에요")
        return JSONResponse({"started": True}, status_code=202)

    @app.get("/api/sync/history")
    def sync_history(store_id: int | None = None, limit: int = 200):
        c = conn()
        try:
            return db.list_history(c, store_id=store_id, limit=max(1, min(1000, limit)))
        finally:
            c.close()

    @app.get("/api/sync")
    def sync_status():
        return sync.status()

    @app.post("/api/keyfile/template")
    def keyfile_template():
        """빈 양식을 다운로드 폴더에 저장하고 탐색기로 보여 준다 (프로그램 창에서는 브라우저식 다운로드가 안 됨)."""
        path = keys_file.save_template(downloads_dir())
        open_folder(path)
        return {"path": str(path)}

    @app.post("/api/keyfile")
    async def keyfile_upload(request: Request):
        """keys.properties 업로드: 파일에 적힌 스토어가 곧 전체 스토어 목록."""
        raw = await request.body()
        if len(raw) > 1_000_000:
            raise HTTPException(400, "파일이 너무 커요")
        try:
            keys, problems = keys_file.parse_text(keys_file.decode(raw))
        except keys_file.KeyFileError as e:
            raise HTTPException(400, str(e))
        if not keys and not problems:
            raise HTTPException(400, "등록할 스토어가 없어요. store1, id1, secret1 처럼 값을 적어 주세요.")
        c = conn()
        try:
            # 잘못 적힌 줄이 있으면 실수일 수 있으니 기존 스토어는 지우지 않는다
            count = keys_file.import_into(c, keys, remove_others=not problems)
        finally:
            c.close()
        return {"count": count, "problems": problems}

    app.mount("/", StaticFiles(directory=web_dir(), html=True, check_dir=False), name="web")
    return app
