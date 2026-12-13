from fastapi.testclient import TestClient

from app import __main__ as main, crypto, db, keys_file
from app.api import create_app
from app.sync import SyncManager

GOOD = """# 주석
store1=무브on
id1 = clientid0001
secret1=$2a$04$SECRETSECRET

STORE2=스토어 v2.0
ID2=cid2
Secret2=$2a$04$S2

store3=
id3=
secret3=
"""


def test_dpapi_roundtrip():
    blob = crypto.protect("$2a$10$abc")
    assert crypto.unprotect(blob) == "$2a$10$abc" and b"$2a$10$abc" not in blob


def test_parse_numbered_keys():
    keys, problems = keys_file.parse_text(GOOD)
    assert [(k.name, k.client_id, k.client_secret) for k in keys] == [
        ("무브on", "clientid0001", "$2a$04$SECRETSECRET"), ("스토어 v2.0", "cid2", "$2a$04$S2")]
    assert problems == []


def test_template_is_38_empty_slots():
    t = keys_file.template()
    assert "store38=\nid38=\nsecret38=" in t and "store39=" not in t
    assert keys_file.parse_text(t) == ([], [])


def test_partial_and_bad_lines_reported_good_ones_kept():
    keys, problems = keys_file.parse_text("store1=A\nid1=x\nsecret1=y\nstore2=B\nid2=z\n이상한 줄\n")
    assert [k.name for k in keys] == ["A"]
    assert any("secret2" in p for p in problems) and any("6번째 줄" in p for p in problems)


def test_decodes_cp949():
    assert keys_file.parse_text(keys_file.decode("store1=가게\nid1=a\nsecret1=b\n".encode("cp949")))[0][0].name == "가게"


def up(c, text, enc="utf-8"):
    return c.post("/api/keyfile", content=text.encode(enc))


def test_upload_sets_store_list():
    c = TestClient(create_app())
    assert c.get("/api/stores").json() == []
    assert up(c, GOOD).json() == {"count": 2, "problems": []}
    stores = c.get("/api/stores").json()
    assert [s["name"] for s in stores] == ["무브on", "스토어 v2.0"]
    assert crypto.unprotect(db.get_store(db.connect(), stores[0]["id"])["secret_enc"]) == "$2a$04$SECRETSECRET"
    SyncManager().run_blocking()
    # 스토어 하나를 빼고 다시 올리면 화면에서도 빠진다, 남은 스토어의 상품은 유지
    only_one = GOOD.replace("STORE2=스토어 v2.0", "STORE2=").replace("ID2=cid2", "ID2=").replace("Secret2=$2a$04$S2", "Secret2=")
    assert up(c, only_one).json()["count"] == 1
    stores = c.get("/api/stores").json()
    assert [s["name"] for s in stores] == ["무브on"] and stores[0]["product_count"] > 0
    assert c.get("/api/products").json()["total"] == stores[0]["product_count"]


def test_upload_with_problems_keeps_existing_stores():
    c = TestClient(create_app())
    up(c, GOOD)
    r = up(c, "store1=무브on\nid1=clientid0001\n").json()
    assert r["count"] == 0 and "secret1" in r["problems"][0]
    assert [s["name"] for s in c.get("/api/stores").json()] == ["무브on", "스토어 v2.0"]


def test_upload_empty_template_is_rejected_and_changes_nothing():
    c = TestClient(create_app())
    up(c, GOOD)
    r = up(c, keys_file.template())
    assert r.status_code == 400 and "store1" in r.json()["detail"]
    assert len(c.get("/api/stores").json()) == 2
    r = up(c, "x")  # 이상한 줄만 있으면 경고로 알려 주고 스토어는 그대로
    assert r.status_code == 200 and r.json()["count"] == 0 and r.json()["problems"]
    assert c.post("/api/keyfile", content=b"\xff\xff\xff").status_code == 400  # 글자를 못 읽는 파일
    assert len(c.get("/api/stores").json()) == 2


def test_template_saved_to_downloads_without_overwrite(tmp_path, monkeypatch):
    monkeypatch.setenv("STORE_MANAGER_DOWNLOADS", str(tmp_path / "dl"))
    c = TestClient(create_app())
    first = c.post("/api/keyfile/template").json()["path"]
    (tmp_path / "dl" / "keys.properties").write_text("내 키", encoding="utf-8")
    second = c.post("/api/keyfile/template").json()["path"]
    assert first.endswith("keys.properties") and second.endswith("keys (2).properties")
    assert (tmp_path / "dl" / "keys.properties").read_text(encoding="utf-8") == "내 키"  # 이미 있는 파일은 그대로
    assert "store38=" in open(second, encoding="utf-8").read()


def test_prepare_drops_old_fake_data_once():
    conn = db.connect()
    db.upsert_store(conn, "무브on", "x", crypto.protect("y"))
    SyncManager().run_blocking()  # 예전 버전 가짜 모드로 받은 상품이 남아 있는 상황
    assert db.query_products(conn)[1] > 0
    main.prepare()
    assert db.query_products(conn)[1] == 0 and [s["name"] for s in db.list_stores(conn)] == ["무브on"]
    SyncManager().run_blocking()
    main.prepare()  # 두 번째 실행부터는 상품을 지우지 않음
    assert db.query_products(conn)[1] > 0
