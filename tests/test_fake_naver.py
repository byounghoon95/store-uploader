import pytest

from app.naver.base import NaverError
from tests.fake_naver import FakeNaverClient


def all_items(c):
    out, page = [], 1
    while True:
        items, total = c.list_products(page, 100)
        out += items
        if len(out) >= total or not items:
            return out, total
        page += 1


def test_fake_is_deterministic():
    a1 = FakeNaverClient("무브on").list_products(1, 20)[0]
    a2 = FakeNaverClient("무브on").list_products(1, 20)[0]
    b = FakeNaverClient("신솔").list_products(1, 20)[0]
    assert a1 == a2 and a1 != b


def test_fake_paging_total():
    items, total = all_items(FakeNaverClient("무브on"))
    assert len(items) == total and 150 <= total <= 450
    assert len({i.origin_no for i in items}) == total


def test_fake_delete_then_missing():
    c = FakeNaverClient("무브on")
    no = c.list_products(1, 1)[0][0].origin_no
    c.delete_product(no)
    assert no not in {i.origin_no for i in all_items(c)[0]}
    with pytest.raises(NaverError) as e:
        c.delete_product(no)
    assert e.value.kind == "notfound"


def test_fake_options_match_product():
    c = FakeNaverClient("무브on")
    p = c.list_products(1, 1)[0][0]
    opts = c.get_options(p.origin_no)
    assert len(opts) >= 2 and opts[0].price == p.price


def test_fake_fail_kind():
    with pytest.raises(NaverError) as e:
        FakeNaverClient("x", fail_kind="ip").list_products(1, 10)
    assert e.value.kind == "ip"
