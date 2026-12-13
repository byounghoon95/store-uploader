import pytest


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_MANAGER_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def no_real_naver(monkeypatch):
    """테스트에서는 절대 실제 네이버를 부르지 않는다: 클라이언트 생성을 가짜로 바꾼다."""
    import app.naver as naver
    from tests.fake_naver import FakeNaverClient
    naver.reset_clients()
    monkeypatch.setattr(naver, "_build", lambda store: FakeNaverClient(store["name"]))
    yield
    naver.reset_clients()


@pytest.fixture
def conn(home):
    from app import db
    c = db.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def no_page_delay(monkeypatch):
    """동기화의 페이지 사이 쉬는 시간이 테스트를 느리게 하지 않게 한다."""
    import app.sync as sync
    monkeypatch.setattr(sync, "_sleep", lambda s: None)
