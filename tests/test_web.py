from fastapi.testclient import TestClient

from app.api import create_app


def test_index_served():
    c = TestClient(create_app())
    r = c.get("/")
    assert r.status_code == 200 and "Store Manager" in r.text
    for f in ("/app.js", "/app.css"):
        assert c.get(f).status_code == 200
