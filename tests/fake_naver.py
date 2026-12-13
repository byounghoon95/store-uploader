"""테스트 전용 가짜 네이버: 실제 API를 부르지 않고 스토어 이름으로 고정된 상품을 만든다."""
import random
import time
import zlib
from dataclasses import replace
from datetime import date, timedelta

from app.naver.base import NaverError, ProductOption, ProductSummary

ITEMS = [
    ("오토바이 범용 윈드스크린 바람막이", ["2.5mm 리플렉터", "3mm 리플렉터"]),
    ("비닐하우스 지붕 눈 제거용 제설 장대", ["70x18cm (2-4m)", "78x18cm (2-4m)", "70x18cm (3-6m)", "78x18cm (3-6m)"]),
    ("자동차 광택기 연마기 왁싱 드릴 세트", ["스트레이트 1인치", "스트레이트 2인치", "편심 1인치", "편심 2인치"]),
    ("휴대용 보냉 아이스박스", ["34L", "45L 쿨러", "45L 화이트", "52L", "62L"]),
    ("에어 모따기 공압 디버링 공구", ["알루미늄 칼 2개", "강철 칼 2개", "알루미늄 칼 10개", "강철 칼 10개"]),
    ("원목 화분대 이동식 거치대", ["5단", "6단", "7단"]),
    ("원터치 캠핑 그늘막 텐트", ["2인용", "4인용"]),
    ("LED 센서등 무선 충전식", ["화이트", "웜화이트", "3개 세트"]),
    ("방수 등산 배낭 대용량", ["40L 블랙", "40L 그레이", "60L 블랙"]),
    ("무선 핸디 청소기 차량용", ["기본형", "고출력형"]),
    ("네오디움 자석 원형 강력 자석", ["10mm 10개", "20mm 10개", "30mm 5개"]),
    ("냉장고 자석 메모 홀더", ["화이트", "블랙"]),
]
SUFFIX = ["대용량", "고급형", "2026 신형", "가정용", "휴대용", "특가"]
STATUS = ["SALE"] * 5 + ["SUSPENSION", "OUTOFSTOCK", "WAIT"]


class FakeNaverClient:
    def __init__(self, store_name: str, *, fail_kind: str | None = None, delay: float = 0.0):
        self.fail_kind = fail_kind
        self.delay = delay
        rnd = random.Random(zlib.crc32(store_name.encode("utf-8")))
        base_no = 9_000_000_000 + rnd.randrange(0, 900_000_000)
        self._products: list[ProductSummary] = []
        self._options: dict[int, list[ProductOption]] = {}
        for i in range(rnd.randint(150, 450)):
            title, opts = rnd.choice(ITEMS)
            price = rnd.randrange(100, 1000) * 100
            no = base_no + i * 7
            self._products.append(ProductSummary(
                origin_no=no, channel_no=no + 1_000_000_000, name=f"{title} {rnd.choice(SUFFIX)}",
                price=price, status=rnd.choice(STATUS), image_url=None,
                reg_date=(date(2026, 12, 9) - timedelta(days=rnd.randrange(120))).isoformat(),
            ))
            k = max(2, rnd.randint(1, len(opts)))
            self._options[no] = [ProductOption(name, price + j * rnd.randrange(0, 31) * 100, None)
                                 for j, name in enumerate(opts[:k])]

    def _check(self):
        if self.delay:
            time.sleep(self.delay)
        if self.fail_kind:
            raise NaverError(self.fail_kind, "가짜 오류")

    def list_products(self, page: int, size: int):
        self._check()
        start = (page - 1) * size
        return self._products[start:start + size], len(self._products)

    def get_options(self, origin_no: int):
        self._check()
        if origin_no not in self._options:
            raise NaverError("notfound")
        return list(self._options[origin_no])

    def delete_product(self, origin_no: int) -> None:
        self._check()
        if origin_no not in self._options:
            raise NaverError("notfound")
        del self._options[origin_no]
        self._products = [p for p in self._products if p.origin_no != origin_no]

    def update_price(self, origin_no: int, price: int) -> None:
        self._check()
        if origin_no not in self._options:
            raise NaverError("notfound")
        self._products = [replace(p, price=price) if p.origin_no == origin_no else p for p in self._products]
