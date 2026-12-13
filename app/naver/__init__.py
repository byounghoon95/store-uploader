_clients: dict = {}


def reset_clients() -> None:
    _clients.clear()


def _real_build(store_row):
    from app import crypto
    from app.naver.real import RealNaverClient
    return RealNaverClient(store_row["client_id"], crypto.unprotect(store_row["secret_enc"]))


_build = _real_build  # 테스트에서 가짜로 바꿔 끼운다


def make_client(store_row):
    """스토어별 네이버 클라이언트를 세션 동안 재사용한다 (토큰 재사용). 키가 바뀌면 새로 만든다."""
    key = (store_row["name"], store_row["client_id"], bytes(store_row["secret_enc"]))
    if key not in _clients:
        _clients[key] = _build(store_row)
    return _clients[key]
