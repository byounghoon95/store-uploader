"""실행 진입점: 내부 서버를 띄우고 프로그램 창(없으면 브라우저)을 연다."""
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser

import httpx


def find_free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _fix_windowed_streams() -> None:
    # 콘솔 없는 exe에서는 stdout/stderr가 None이라 로그 출력 시 죽는다 → 데이터 폴더의 로그 파일로
    if sys.stdout is None or sys.stderr is None:
        from app.config import data_dir
        log = open(data_dir() / "app.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log


def _wait_ready(url: str, timeout: float = 10) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            if httpx.get(url + "/", timeout=1).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    return False


def prepare() -> None:
    """실행 준비: 예전 버전의 가짜 데이터 지우기."""
    from app import config, db

    conn = db.connect()
    try:
        if config.needs_fake_cleanup():
            db.clear_products(conn)
            with conn:
                conn.execute("UPDATE stores SET status='unknown', last_error=NULL, last_sync=NULL")
            config.mark_cleaned()
    finally:
        conn.close()


def main() -> None:
    _fix_windowed_streams()
    prepare()
    import uvicorn
    from app.api import create_app

    port = find_free_port()
    token = secrets.token_urlsafe(24)
    base = f"http://127.0.0.1:{port}"
    url = f"{base}/?t={token}"
    server = uvicorn.Server(uvicorn.Config(create_app(token=token), host="127.0.0.1", port=port, log_config=None, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    _wait_ready(base)

    if os.environ.get("STORE_MANAGER_BROWSER") != "1":
        try:
            import webview
            webview.create_window("Store Manager", url, width=1400, height=900, min_size=(1000, 650))
            webview.start()
            return
        except Exception as e:  # WebView2 없음 등 → 브라우저로
            print(f"창 열기 실패, 브라우저로 엽니다: {e!r}")
    webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
