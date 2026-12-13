from dataclasses import dataclass
from typing import Literal, Protocol

STATUS_LABELS = {"SALE": "판매중", "SUSPENSION": "판매중지", "OUTOFSTOCK": "품절", "WAIT": "승인대기"}

ERROR_MESSAGES = {
    "ip": "등록되지 않은 IP (커머스API센터에 이 PC의 IP를 등록하세요)",
    "auth": "API 키 오류",
    "rate": "호출 제한 — 잠시 후 다시 시도",
    "notfound": "상품이 이미 없어요",
}


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, "기타")


@dataclass(frozen=True)
class ProductSummary:
    origin_no: int
    channel_no: int
    name: str
    price: int
    status: str
    image_url: str | None
    reg_date: str


@dataclass(frozen=True)
class ProductOption:
    name: str
    price: int
    image_url: str | None


class NaverError(Exception):
    def __init__(self, kind: Literal["ip", "auth", "rate", "notfound", "other"], message: str = ""):
        super().__init__(message or kind)
        self.kind = kind
        self.message = message

    def korean(self) -> str:
        return ERROR_MESSAGES.get(self.kind) or self.message or "알 수 없는 오류"


class NaverClient(Protocol):
    def list_products(self, page: int, size: int) -> tuple[list[ProductSummary], int]: ...
    def get_options(self, origin_no: int) -> list[ProductOption]: ...
    def delete_product(self, origin_no: int) -> None: ...
    def update_price(self, origin_no: int, price: int) -> None: ...
