import base64
import json
from urllib.parse import parse_qs

import bcrypt
import httpx
import pytest

from app.naver.base import NaverError
from app.naver.real import RealNaverClient

SECRET = bcrypt.gensalt(rounds=4).decode()
TS = 1765270000000


def make(handler, sleeps=None):
    def guard(request):
        assert request.url.host == "api.commerce.naver.com"
        if request.url.path == "/external/v1/oauth2/token":
            guard.token_calls += 1
            guard.token_form = parse_qs(request.content.decode())
            return httpx.Response(200, json={"access_token": "T", "expires_in": 10800, "token_type": "Bearer"})
        assert request.headers["Authorization"] == "Bearer T"
        return handler(request)
    guard.token_calls = 0
    http = httpx.Client(transport=httpx.MockTransport(guard), base_url="https://api.commerce.naver.com")
    sl = sleeps if sleeps is not None else []
    client = RealNaverClient("cid", SECRET, http=http, sleep=sl.append, now_ms=lambda: TS)
    return client, guard


SEARCH = {"contents": [{"originProductNo": 111, "channelProducts": [{
    "channelProductNo": 222, "name": "캠핑 의자", "salePrice": 28900, "statusType": "SALE",
    "representativeImage": {"url": "https://img/1.jpg"}, "regDate": "2026-11-02T10:00:00.0+09:00"}]}],
    "totalElements": 731}


def test_token_signature():
    c, g = make(lambda r: httpx.Response(200, json=SEARCH))
    c.list_products(1, 50)
    f = g.token_form
    assert f["client_id"] == ["cid"] and f["timestamp"] == [str(TS)]
    assert f["grant_type"] == ["client_credentials"] and f["type"] == ["SELF"]
    signed = base64.b64decode(f["client_secret_sign"][0])
    assert bcrypt.checkpw(f"cid_{TS}".encode(), signed)


def test_token_reused():
    c, g = make(lambda r: httpx.Response(200, json=SEARCH))
    c.list_products(1, 50)
    c.list_products(2, 50)
    assert g.token_calls == 1


def test_list_parses_summary():
    seen = {}
    def h(r):
        seen.update(path=r.url.path, method=r.method, body=json.loads(r.content))
        return httpx.Response(200, json=SEARCH)
    c, _ = make(h)
    items, total = c.list_products(3, 50)
    assert seen == {"path": "/external/v1/products/search", "method": "POST", "body": {"page": 3, "size": 50}}
    assert total == 731
    p = items[0]
    assert (p.origin_no, p.channel_no, p.name, p.price, p.status, p.image_url, p.reg_date) == \
        (111, 222, "캠핑 의자", 28900, "SALE", "https://img/1.jpg", "2026-11-02")


def test_options_parse():
    body = {"originProduct": {"salePrice": 10000, "detailAttribute": {"optionInfo": {"optionCombinations": [
        {"optionName1": "블랙", "optionName2": "L", "price": 0},
        {"optionName1": "화이트", "optionName2": "XL", "price": 2000}]}}}}
    def h(r):
        assert r.method == "GET" and r.url.path == "/external/v2/products/origin-products/111"
        return httpx.Response(200, json=body)
    c, _ = make(h)
    opts = c.get_options(111)
    assert [(o.name, o.price) for o in opts] == [("블랙 / L", 10000), ("화이트 / XL", 12000)]


def test_options_none():
    c, _ = make(lambda r: httpx.Response(200, json={"originProduct": {"salePrice": 5000, "detailAttribute": {}}}))
    assert c.get_options(1) == []


def test_delete_calls_endpoint():
    seen = []
    def h(r):
        seen.append((r.method, r.url.path))
        return httpx.Response(200, json={})
    c, _ = make(h)
    c.delete_product(111)
    assert seen == [("DELETE", "/external/v2/products/origin-products/111")]


def test_rate_limit_retry():
    calls = iter([429, 429, 200])
    sleeps = []
    c, _ = make(lambda r: httpx.Response(next(calls), json=SEARCH), sleeps)
    c.list_products(1, 50)
    assert sleeps == [1, 2]


def test_rate_limit_gives_up():
    sleeps = []
    c, _ = make(lambda r: httpx.Response(429, json={}), sleeps)
    with pytest.raises(NaverError) as e:
        c.list_products(1, 50)
    assert e.value.kind == "rate" and sleeps == [1, 2, 4]


@pytest.mark.parametrize("status,body,kind", [
    (403, {"code": "GW.IP_NOT_ALLOWED", "message": "IP not allowed"}, "ip"),
    (401, {"code": "GW.AUTHN"}, "auth"),
    (404, {}, "notfound"),
    (500, {}, "other"),
])
def test_error_mapping(status, body, kind):
    c, _ = make(lambda r: httpx.Response(status, json=body))
    with pytest.raises(NaverError) as e:
        c.delete_product(1)
    assert e.value.kind == kind


def test_token_ip_error():
    def guard(r):
        return httpx.Response(403, json={"code": "GW.IP_NOT_ALLOWED"})
    http = httpx.Client(transport=httpx.MockTransport(guard), base_url="https://api.commerce.naver.com")
    c = RealNaverClient("cid", SECRET, http=http, sleep=lambda s: None, now_ms=lambda: TS)
    with pytest.raises(NaverError) as e:
        c.list_products(1, 1)
    assert e.value.kind == "ip"


def test_update_price_gets_then_puts_full_product():
    original = {"originProduct": {"salePrice": 10000, "name": "의자", "detailAttribute": {"x": 1}},
                "smartstoreChannelProduct": {"channelProductName": "의자"}, "windowChannelProduct": None}
    seen = []
    def h(r):
        seen.append((r.method, r.url.path, json.loads(r.content) if r.content else None))
        return httpx.Response(200, json=original if r.method == "GET" else {})
    c, _ = make(h)
    c.update_price(111, 15000)
    assert [(m, p) for m, p, _ in seen] == [("GET", "/external/v2/products/origin-products/111"),
                                           ("PUT", "/external/v2/products/origin-products/111")]
    sent = seen[1][2]
    assert sent["originProduct"]["salePrice"] == 15000
    assert sent["originProduct"]["detailAttribute"] == {"x": 1}
    assert sent["smartstoreChannelProduct"] == {"channelProductName": "의자"}
    assert "windowChannelProduct" not in sent


def test_bad_request_shows_naver_reason():
    def h(r):
        if r.method == "GET":
            return httpx.Response(200, json={"originProduct": {"salePrice": 1}})
        return httpx.Response(400, json={"code": "BadRequest", "message": "요청이 올바르지 않습니다.",
                                         "invalidInputs": [{"name": "x", "message": "옵션가는 판매가의 50% 이내"}]})
    c, _ = make(h)
    with pytest.raises(NaverError) as e:
        c.update_price(1, 100)
    assert e.value.kind == "other" and "50%" in e.value.korean()
