"""네이버 커머스 API 실제 연결. 개발·테스트에서는 http 인자로 가짜 응답만 쓴다."""
import base64
import time

import bcrypt
import httpx

from app.naver.base import NaverError, ProductOption, ProductSummary

BASE_URL = "https://api.commerce.naver.com"
RETRY_WAITS = (1, 2, 4)


class RealNaverClient:
    def __init__(self, client_id: str, client_secret: str, *, http: httpx.Client | None = None,
                 sleep=time.sleep, now_ms=lambda: int(time.time() * 1000)):
        self.client_id = client_id
        self.client_secret = client_secret
        self.http = http or httpx.Client(base_url=BASE_URL, timeout=20)
        self.sleep = sleep
        self.now_ms = now_ms
        self._token: str | None = None
        self._token_until = 0.0

    # ---- 인증 ----
    def _sign(self, ts: int) -> str:
        hashed = bcrypt.hashpw(f"{self.client_id}_{ts}".encode(), self.client_secret.encode())
        return base64.b64encode(hashed).decode()

    def _get_token(self) -> str:
        now = self.now_ms()
        if self._token and now < self._token_until:
            return self._token
        res = self._send("POST", "/external/v1/oauth2/token", auth=False, data={
            "client_id": self.client_id, "timestamp": str(now), "grant_type": "client_credentials",
            "client_secret_sign": self._sign(now), "type": "SELF"})
        body = res.json()
        self._token = body["access_token"]
        self._token_until = now + (int(body.get("expires_in", 3600)) - 60) * 1000
        return self._token

    # ---- 공통 호출 ----
    def _send(self, method: str, path: str, *, auth: bool = True, **kw) -> httpx.Response:
        for attempt in range(len(RETRY_WAITS) + 1):
            headers = {"Authorization": f"Bearer {self._get_token()}"} if auth else {}
            try:
                res = self.http.request(method, path, headers=headers, **kw)
            except httpx.HTTPError as e:
                raise NaverError("other", f"네트워크 오류: {e.__class__.__name__}")
            if res.status_code == 429:
                if attempt < len(RETRY_WAITS):
                    self.sleep(RETRY_WAITS[attempt])
                    continue
                raise NaverError("rate")
            if res.is_success:
                return res
            raise _to_error(res)
        raise NaverError("rate")

    # ---- 기능 ----
    def list_products(self, page: int, size: int):
        body = self._send("POST", "/external/v1/products/search", json={"page": page, "size": size}).json()
        items = []
        for c in body.get("contents") or []:
            ch = (c.get("channelProducts") or [{}])[0]
            items.append(ProductSummary(
                origin_no=int(c["originProductNo"]),
                channel_no=int(ch.get("channelProductNo") or 0),
                name=ch.get("name") or "",
                price=int(ch.get("salePrice") or 0),
                status=ch.get("statusType") or "",
                image_url=(ch.get("representativeImage") or {}).get("url"),
                reg_date=(ch.get("regDate") or "")[:10],
            ))
        return items, int(body.get("totalElements") or 0)

    def get_options(self, origin_no: int):
        body = self._send("GET", f"/external/v2/products/origin-products/{origin_no}").json()
        op = body.get("originProduct") or {}
        base = int(op.get("salePrice") or 0)
        combos = ((op.get("detailAttribute") or {}).get("optionInfo") or {}).get("optionCombinations") or []
        out = []
        for c in combos:
            name = " / ".join(str(c[k]) for k in ("optionName1", "optionName2", "optionName3", "optionName4") if c.get(k))
            out.append(ProductOption(name, base + int(c.get("price") or 0), None))
        return out

    def delete_product(self, origin_no: int) -> None:
        self._send("DELETE", f"/external/v2/products/origin-products/{origin_no}")

    def update_price(self, origin_no: int, price: int) -> None:
        """원상품을 받아 판매가만 바꿔 다시 저장한다 (원상품 수정 API는 전체 내용을 요구함)."""
        path = f"/external/v2/products/origin-products/{origin_no}"
        body = self._send("GET", path).json()
        if not isinstance(body.get("originProduct"), dict):
            raise NaverError("other", "상품 정보를 읽지 못했어요")
        body["originProduct"]["salePrice"] = int(price)
        self._send("PUT", path, json={k: v for k, v in body.items() if v is not None})


def _to_error(res: httpx.Response) -> NaverError:
    text = res.text or ""
    if res.status_code == 403 and "IP" in text.upper():
        return NaverError("ip")
    if res.status_code in (401, 403):
        return NaverError("auth")
    if res.status_code == 404:
        return NaverError("notfound")
    return NaverError("other", _reason(res) or f"네이버 응답 오류 ({res.status_code})")


def _reason(res: httpx.Response) -> str:
    """400 등에서 네이버가 알려 주는 사유 (예: 옵션가 범위 초과)를 꺼낸다."""
    try:
        body = res.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    parts = [str(i.get("message")) for i in body.get("invalidInputs") or [] if isinstance(i, dict) and i.get("message")]
    msg = " / ".join(parts) or str(body.get("message") or "")
    return msg[:200]
