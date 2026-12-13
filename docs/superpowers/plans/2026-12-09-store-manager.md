# 스토어 매니저 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 네이버 스마트스토어 38개의 상품을 동기화·조회·삭제하는(업로드는 목업) 윈도우 exe 프로그램.

**Architecture:** FastAPI 로컬 서버(127.0.0.1)가 SQLite와 `NaverClient`(Fake/Real)를 감싸고, 정적 HTML/JS 화면을 pywebview 창으로 띄운다. 기본은 Fake 모드이며 개발·테스트에서 실제 네이버 API를 절대 호출하지 않는다. PyInstaller로 one-file exe를 만든다.

**Tech Stack:** Python 3.14(설치된 버전), FastAPI, uvicorn, httpx, bcrypt, openpyxl, python-multipart, pywebview, pytest, PyInstaller. 화면은 빌드 도구 없는 HTML/CSS/JS.

**Spec:** `docs/superpowers/specs/2026-12-09-store-manager-design.md` (화면 원형: `spike/mockup.html`)

## Global Constraints
- 개발·테스트 중 실제 네이버 API 호출 금지. `RealNaverClient` 테스트는 `httpx.MockTransport`만 사용. 기본 모드 = `fake`.
- 데이터 위치: `%APPDATA%\StoreManager\data.db`. 테스트는 `STORE_MANAGER_HOME` 환경변수로 임시 폴더를 쓴다.
- Client Secret은 Windows DPAPI로 암호화해서 저장. 엑셀 원본은 복사하지 않음. 키를 로그·응답에 평문으로 내보내지 않음(Client ID는 끝 4자리만).
- 서버는 `127.0.0.1`에만 바인딩.
- 확인 없이 삭제 금지(화면에서 확인 창 필수).
- 화면 문구는 한국어, 시안 `spike/mockup.html`의 구성·스타일을 따름.
- 이 폴더는 git 저장소가 아님 → 커밋 단계 없음(사용자가 요청하면 추가).
- 실행: `python -m pytest`, 앱 실행 `python -m app`.

## Review Focus
1. API 키 엑셀에 빈 행·앞뒤 공백·추가 열이 있음 → 빈 행은 건너뛰고 공백은 잘라서 정상 등록. (Task 2 `test_import_skips_blank_and_trims`)
2. 같은 엑셀을 다시 불러옴 → 스토어 중복 없이 키만 갱신, 기존 상품 유지. (Task 2 `test_reimport_updates_not_duplicates`)
3. 스토어 동기화가 중간 페이지에서 실패 → 그 스토어의 기존 상품은 그대로, 오류 사유 기록. (Task 5 `test_failed_store_keeps_old_products`)
4. 일괄 삭제 중 일부 실패 → 성공한 것만 로컬에서 제거, 실패 건은 사유와 함께 응답. (Task 6 `test_delete_partial_failure`)
5. 가짜↔실제 모드 전환 → 상품 목록을 비워서 가짜 상품번호로 실제 삭제가 나가지 않게 함. 동기화 중 재클릭은 409. (Task 6 `test_mode_switch_clears_products`, `test_sync_twice_conflict`)

---

## File Structure
```
requirements.txt
app/__init__.py
app/__main__.py        # 실행 진입점: 서버 스레드 + 창
app/config.py          # 데이터 폴더 경로, 모드 읽기/쓰기
app/db.py              # SQLite 스키마·조회·저장
app/crypto.py          # DPAPI 암복호화 (ctypes)
app/keys_excel.py      # API 키 엑셀 파싱
app/naver/__init__.py  # make_client()
app/naver/base.py      # 데이터클래스, NaverError, NaverClient Protocol
app/naver/fake.py      # FakeNaverClient
app/naver/real.py      # RealNaverClient
app/sync.py            # SyncManager
app/api.py             # FastAPI 라우트 + 정적 파일
app/web/index.html, app/web/app.css, app/web/app.js
build/store_manager.spec, build/사용안내.txt
tests/conftest.py, tests/test_*.py
```

---

### Task 1: 프로젝트 골격 + 설정 + DB

**Files:**
- Create: `requirements.txt`, `app/__init__.py`, `app/config.py`, `app/db.py`, `tests/conftest.py`, `tests/test_db.py`

**Interfaces:**
- Produces:
  - `config.data_dir() -> Path` (`STORE_MANAGER_HOME` 우선, 없으면 `%APPDATA%\StoreManager`, 없으면 생성)
  - `config.get_mode() -> Literal["fake","real"]`, `config.set_mode(mode) -> None` (`settings.json`, 기본 `"fake"`)
  - `db.connect() -> sqlite3.Connection` (row_factory=sqlite3.Row, 스키마 생성 포함)
  - 테이블 `stores(id INTEGER PK, name TEXT UNIQUE, client_id TEXT, secret_enc BLOB, status TEXT DEFAULT 'unknown', last_error TEXT, last_sync TEXT)`
  - 테이블 `products(id INTEGER PK, store_id INT, origin_no INT, channel_no INT, name TEXT, price INT, status TEXT, image_url TEXT, reg_date TEXT, options_json TEXT, UNIQUE(store_id, origin_no))`
  - `db.upsert_store(conn, name, client_id, secret_enc) -> int`
  - `db.list_stores(conn) -> list[dict]` (`client_id`는 `"••••" + 끝4자리`로 가려서, `product_count` 포함)
  - `db.get_store(conn, store_id) -> sqlite3.Row` (secret 포함, 내부용)
  - `db.set_store_status(conn, store_id, status, error=None, synced_at=None)`
  - `db.replace_products(conn, store_id, items: list[ProductSummary]) -> None` (한 트랜잭션: 해당 스토어 행 삭제 후 삽입)
  - `db.query_products(conn, store_id=None, status=None, q=None, page=1, size=100) -> tuple[list[dict], int]` (q는 이름 LIKE 또는 상품번호 일치, 정렬 reg_date DESC, id DESC)
  - `db.get_product(conn, product_id) -> sqlite3.Row | None`, `db.set_options(conn, product_id, options_json)`, `db.delete_products(conn, ids: list[int])`, `db.clear_products(conn)`

- [ ] **Step 1:** `requirements.txt` 작성(fastapi, uvicorn, httpx, bcrypt, openpyxl, python-multipart, pywebview, pytest, pyinstaller), `python -m pip install -r requirements.txt`. pywebview 설치가 3.14에서 실패하면 기록만 하고 계속(Task 8에서 브라우저 열기로 대체).
- [ ] **Step 2:** `tests/conftest.py`: `tmp_path`로 `STORE_MANAGER_HOME`을 설정하는 autouse fixture, `conn` fixture.
- [ ] **Step 3: 실패하는 테스트 작성** (`tests/test_db.py`)
  - `test_mode_defaults_to_fake`: `get_mode() == "fake"`; `set_mode("real")` 후 `"real"`.
  - `test_replace_products_scoped_to_store`: 스토어 A·B 각각 2개 저장 → A를 1개로 교체 → A 1개, B 2개.
  - `test_query_filters_and_paging`: 250개 저장(상태 섞기) → `size=100, page=3` → 50행, total 250; `status="SALE"` 필터; `q="캠핑"` 이름 검색; `q`에 상품번호 문자열 → 1건.
  - `test_list_stores_masks_client_id`: `client_id="abcdefgh1234"` → `"••••1234"`, 평문 포함 안 됨.
- [ ] **Step 4:** `python -m pytest tests/test_db.py -v` → FAIL(모듈 없음).
- [ ] **Step 5:** `app/config.py`, `app/db.py` 구현. (`ProductSummary`는 Task 3에서 정의되므로 여기서는 속성 접근만 하는 duck typing; 테스트는 `types.SimpleNamespace` 사용)
- [ ] **Step 6:** `python -m pytest tests/test_db.py -v` → PASS.

### Task 2: DPAPI 암호화 + API 키 엑셀 불러오기

**Files:**
- Create: `app/crypto.py`, `app/keys_excel.py`, `tests/test_keys.py`

**Interfaces:**
- Consumes: `db.upsert_store`, `db.list_stores`
- Produces:
  - `crypto.protect(text: str) -> bytes`, `crypto.unprotect(blob: bytes) -> str` (ctypes로 `crypt32.CryptProtectData/CryptUnprotectData`, LocalFree 호출)
  - `keys_excel.parse(path_or_bytes) -> list[StoreKey]`, `StoreKey(name: str, client_id: str, client_secret: str)` (첫 시트, 1행 헤더 건너뜀, A/B/C열)
  - `keys_excel.import_into(conn, keys: list[StoreKey]) -> int` (등록·갱신된 수)
  - `keys_excel.KeyFileError(Exception)`: 열이 3개 미만이거나 유효 행 0개일 때, 한국어 메시지

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_dpapi_roundtrip`: `unprotect(protect("$2a$10$abc")) == "$2a$10$abc"` 이고 `protect(...)`에 평문 바이트가 없음.
  - `test_import_skips_blank_and_trims`: openpyxl로 만든 파일(헤더, `" 무브on "`, 빈 행, D열 메모 있는 행) → 2개, 이름 `"무브on"`.
  - `test_reimport_updates_not_duplicates`: 같은 스토어 두 번 import(두 번째는 secret 변경) → 스토어 1개, `unprotect(get_store(...)["secret_enc"])`가 새 값, 기존 products 유지.
  - `test_bad_file_raises`: 열 2개짜리 → `KeyFileError`.
- [ ] **Step 2:** `python -m pytest tests/test_keys.py -v` → FAIL.
- [ ] **Step 3:** 구현.
- [ ] **Step 4:** `python -m pytest tests/test_keys.py -v` → PASS.

### Task 3: 네이버 계층 기본형 + FakeNaverClient

**Files:**
- Create: `app/naver/__init__.py`, `app/naver/base.py`, `app/naver/fake.py`, `tests/test_fake_client.py`

**Interfaces:**
- Produces:
  - `ProductSummary(origin_no:int, channel_no:int, name:str, price:int, status:str, image_url:str|None, reg_date:str)` (dataclass; reg_date `YYYY-MM-DD`)
  - `ProductOption(name:str, price:int, image_url:str|None)`
  - `NaverError(kind: Literal["ip","auth","rate","notfound","other"], message: str)`
  - `NaverClient` Protocol: `list_products(page:int, size:int) -> tuple[list[ProductSummary], int]`, `get_options(origin_no:int) -> list[ProductOption]`, `delete_product(origin_no:int) -> None`
  - `STATUS_LABELS = {"SALE":"판매중","SUSPENSION":"판매중지","OUTOFSTOCK":"품절","WAIT":"승인대기"}` (그 외는 "기타")
  - `FakeNaverClient(store_name: str, *, fail_kind: str|None=None, delay: float=0.0)`: 스토어 이름으로 시드 고정, 스토어당 150~450개, 상품명·옵션은 시안 `ITEMS`와 같은 계열, 이미지 URL은 `None`(화면이 이모지/색 자리표시). 삭제는 내부 목록에서 제거.
  - `make_client(store_row, mode) -> NaverClient` (`fake`면 Fake, 스토어 이름이 환경변수 `STORE_MANAGER_FAKE_FAIL`에 있으면 `fail_kind="ip"`; `real`이면 RealNaverClient — Task 4 전에는 NotImplementedError)
- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_fake_is_deterministic`: 같은 이름 두 인스턴스의 1페이지 결과가 같음, 다른 이름이면 다름.
  - `test_fake_paging_total`: 모든 페이지를 size=100으로 모으면 개수 == total, origin_no 중복 없음.
  - `test_fake_delete_then_missing`: 삭제 후 목록에 없음, 같은 번호 재삭제 → `NaverError(kind="notfound")`.
  - `test_fake_fail_kind`: `fail_kind="ip"` → `list_products`가 `NaverError(kind="ip")`.
- [ ] **Step 2:** FAIL 확인 → **Step 3:** 구현 → **Step 4:** `python -m pytest tests/test_fake_client.py -v` PASS.

### Task 4: RealNaverClient (네트워크 없이 테스트)

**Files:**
- Create: `app/naver/real.py`, `tests/test_real_client.py`
- Modify: `app/naver/__init__.py` (`make_client` real 분기)

**Interfaces:**
- Consumes: `base.*`, `crypto.unprotect`
- Produces: `RealNaverClient(client_id: str, client_secret: str, *, http: httpx.Client|None=None, sleep=time.sleep, now_ms=lambda: int(time.time()*1000))`
- 고정값(공식 문서 기준, 실제 호출로 확인하지 말 것):
  - 기본 URL `https://api.commerce.naver.com`
  - 토큰: `POST /external/v1/oauth2/token` form `client_id`, `timestamp`, `grant_type=client_credentials`, `type=SELF`, `client_secret_sign = base64(bcrypt.hashpw(f"{client_id}_{timestamp}".encode(), client_secret.encode()))`. 토큰은 `expires_in` 만료 60초 전까지 재사용.
  - 목록: `POST /external/v1/products/search` JSON `{"page":p,"size":s}` → `contents[].originProductNo`, `contents[].channelProducts[0]`의 `channelProductNo, name, salePrice, statusType, representativeImage.url, regDate`; total = `totalElements`.
  - 상세: `GET /external/v2/products/origin-products/{no}` → `originProduct.detailAttribute.optionInfo.optionCombinations[]`의 `optionName1..4`를 " / "로 이어 이름, `salePrice + price`를 가격; 옵션 없으면 빈 목록.
  - 삭제: `DELETE /external/v2/products/origin-products/{no}`.
  - 오류 매핑: 403 + 본문에 `IP` 포함 → `ip`; 401/403 → `auth`; 429 → 1초·2초·4초 대기 후 재시도, 그래도 실패 시 `rate`; 404 → `notfound`; 그 외 → `other`(메시지에 상태코드).
- [ ] **Step 1: 실패하는 테스트 작성** (모두 `httpx.MockTransport` 핸들러; 핸들러는 `request.url.host`가 `api.commerce.naver.com`인지 단언)
  - `test_token_signature`: 고정 `now_ms`, 테스트용 bcrypt salt로 만든 secret → 전송된 `client_secret_sign`을 `bcrypt.checkpw`로 검증, `type=SELF`.
  - `test_token_reused`: 목록 2번 호출 → 토큰 요청 1번.
  - `test_list_parses_summary`: 샘플 JSON → `ProductSummary` 필드·total 일치, `regDate` `"2026-11-02T10:00:00.0+09:00"` → `"2026-11-02"`.
  - `test_options_parse`: optionCombinations 2개 → 이름 `"블랙 / L"`, 가격 = salePrice+price.
  - `test_rate_limit_retry`: 429 두 번 후 200 → 성공, sleep 호출 `[1, 2]`.
  - `test_error_mapping`: 403(IP 문구)→ip, 401→auth, 404→notfound, 500→other.
- [ ] **Step 2:** FAIL 확인 → **Step 3:** 구현 → **Step 4:** `python -m pytest tests/test_real_client.py -v` PASS.

### Task 5: 동기화 관리자

**Files:**
- Create: `app/sync.py`, `tests/test_sync.py`

**Interfaces:**
- Consumes: `db.*`, `make_client`, `NaverError`
- Produces:
  - `SyncManager(conn_factory=db.connect, client_factory=make_client, page_size=100)`
  - `start(mode: str) -> bool` (이미 실행 중이면 False; 데몬 스레드)
  - `run_blocking(mode: str) -> None` (테스트용, 같은 로직 동기 실행)
  - `status() -> dict`: `{"running": bool, "done": int, "total": int, "current": str|None, "log": [{"store": str, "ok": bool, "count": int|None, "error": str|None}]}` (최근 순)
  - 오류 사유 한국어: ip → "등록되지 않은 IP (설정에서 내 IP 확인)", auth → "API 키 오류", rate → "호출 제한 — 잠시 후 다시 시도", other → 메시지
- 동작: 스토어를 id 순으로 하나씩, 모든 페이지를 메모리에 모은 뒤 성공 시에만 `replace_products` + `set_store_status(ok, synced_at)`; 실패 시 `set_store_status("error", error)`만.
- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_sync_all_stores`: 스토어 3개(Fake) → `run_blocking("fake")` 후 각 스토어 상품 수 == Fake total, log 3건 ok.
  - `test_failed_store_keeps_old_products`: 2페이지째에서 `NaverError("other")`를 던지는 가짜 클라이언트 → 그 스토어 기존 상품 그대로, status `error`, 다른 스토어는 성공.
  - `test_start_twice_returns_false`: 느린 클라이언트로 `start` 두 번 → 두 번째 False.
- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** `python -m pytest tests/test_sync.py -v` PASS.

### Task 6: FastAPI 라우트

**Files:**
- Create: `app/api.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: Task 1~5 전부
- Produces: `create_app(sync: SyncManager|None=None, ip_lookup=None) -> FastAPI`, `/`에서 `app/web/` 정적 제공
  - `GET /api/stores` → `db.list_stores`
  - `POST /api/stores/import` (multipart `file`) → `{"count": n}`; `KeyFileError` → 400 `{"detail": 메시지}`
  - `GET /api/products?store_id=&status=&q=&page=1&size=100` → `{"items": [...], "total": n}` (item: id, store_id, store_name, origin_no, channel_no, name, price, status, status_label, image_url, reg_date, options|null)
  - `GET /api/products/{id}/options` → 캐시 있으면 그대로, 없으면 `get_options` 후 저장 → `[{"name","price","image_url"}]`; NaverError → 502 한국어 사유
  - `POST /api/products/delete` `{"ids": [int]}` → 스토어별로 클라이언트 만들어 `delete_product`; `notfound`는 성공으로 간주(이미 없음) → `{"deleted":[ids], "failed":[{"id","name","error"}]}`
  - `POST /api/sync` → 202, 실행 중이면 409; `GET /api/sync` → `status()`
  - `GET /api/mode`, `POST /api/mode {"mode"}` → 값이 바뀌면 `clear_products`; 동기화 중이면 409
  - `GET /api/myip` → `ip_lookup()` (기본: `httpx.get("https://api.ipify.org", timeout=5).text`, 버튼 누를 때만); 실패 시 502
- [ ] **Step 1: 실패하는 테스트 작성** (`fastapi.testclient.TestClient`, `ip_lookup=lambda: "1.2.3.4"`)
  - `test_import_and_list_stores`: 엑셀 업로드 → stores 2개, 응답 어디에도 secret 평문 없음.
  - `test_products_query`: 동기화(run_blocking) 후 `GET /api/products?size=50` → 50개, total 일치, status_label 한국어.
  - `test_options_cached`: 같은 상품 두 번 → 클라이언트 `get_options` 1번.
  - `test_delete_partial_failure`: 3개 중 1개 `NaverError("auth")` → deleted 2, failed 1(사유 "API 키 오류"), DB에 1개만 남음.
  - `test_mode_switch_clears_products`: 상품 있는 상태에서 `POST /api/mode real` → 상품 0, mode real.
  - `test_sync_twice_conflict`: 느린 클라이언트로 POST 두 번 → 202, 409.
  - `test_myip`: `{"ip": "1.2.3.4"}`.
- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** `python -m pytest tests/test_api.py -v` PASS.

### Task 7: 화면 (시안 → 실제 API 연결)

**Files:**
- Create: `app/web/index.html`, `app/web/app.css`, `app/web/app.js`
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: Task 6의 엔드포인트
- 시안 `spike/mockup.html`의 마크업·CSS를 옮기고, 가짜 데이터 생성 코드를 API 호출로 교체:
  - 상단: 모드 배지("가짜 데이터 모드"/"실제 연결 모드"), "스토어 N개".
  - 조회 탭: 필터·검색(300ms 디바운스)·페이지 크기·페이지 넘김은 서버 쿼리. 행이 그려지면 `options`가 null인 행만 `/options`를 동시 4개까지 요청해 옵션 이미지 5칸·옵션명 채움(이미지 URL이 없으면 시안처럼 색 자리표시). 선택은 id 기준으로 페이지 넘겨도 유지.
  - 동기화: `POST /api/sync` 후 `GET /api/sync`를 500ms마다 폴링, 진행 바·로그(시안 형식), 끝나면 목록 새로고침. 409면 "이미 동기화 중" 토스트.
  - 삭제: 시안 확인 창(스토어별 개수, "되돌릴 수 없어요") → 결과 토스트 "N개 삭제, M개 실패"; 실패가 있으면 사유 목록 창.
  - 업로드 탭: 시안 그대로 목업, 스토어 체크박스는 `/api/stores`로.
  - 설정 탭: 엑셀 선택(`<input type=file accept=.xlsx>`) → import, 내 IP 확인, 스토어 연결 상태표(상태·오류 사유·상품 수·마지막 동기화), 모드 전환(실제 모드로 바꿀 때 "실제 네이버 상품이 삭제될 수 있어요" 확인 창 + 목록이 비워진다는 안내).
  - 스토어가 0개면 조회 탭에 "설정에서 API 키 엑셀을 먼저 불러오세요" 안내와 이동 버튼.
- [ ] **Step 1: 실패하는 테스트 작성:** `test_index_served`: `GET /` 200, `"스토어 매니저"` 포함; `GET /app.js` 200.
- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** `python -m pytest -v` 전체 PASS.
- [ ] **Step 5: 수동 확인 (가짜 모드):** `STORE_MANAGER_HOME`을 임시 폴더로 두고 `python -m uvicorn app.api:create_app --factory --port 8765` 실행 → 브라우저에서 엑셀 불러오기 → 동기화(진행 바, `STORE_MANAGER_FAKE_FAIL=이지앤코코`로 실패 1건 표시) → 필터·검색·페이지 → 옵션 채워짐 → 삭제 확인 창·결과 → 설정 탭 확인. 각 항목 확인 결과를 기록.

### Task 8: 실행기 + exe 패키징 + 안내문

**Files:**
- Create: `app/__main__.py`, `build/store_manager.spec`, `build/사용안내.txt`, `tests/test_main.py`

**Interfaces:**
- Consumes: `api.create_app`
- Produces: `__main__.find_free_port() -> int`, `__main__.main() -> None` (uvicorn을 데몬 스레드로 `127.0.0.1:포트`에 띄우고 `/api/mode` 응답까지 최대 10초 대기 → pywebview 창 "스토어 매니저" 1400x900; pywebview import/시작 실패 시 `webbrowser.open` 후 메인 스레드 대기). PyInstaller 실행 시 `app/web`은 `sys._MEIPASS` 기준 경로로 찾음(`api.py`의 정적 폴더 경로 함수 `web_dir() -> Path`로 처리).
- [ ] **Step 1: 실패하는 테스트:** `test_find_free_port`(바인딩 가능한 포트 반환), `test_web_dir_frozen`(`sys._MEIPASS` monkeypatch 시 그 아래 `app/web`).
- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** `python -m pytest -v` PASS.
- [ ] **Step 5:** `build/store_manager.spec`: onefile, windowed(콘솔 없음), 이름 `스토어매니저`, datas에 `app/web`. `python -m PyInstaller build/store_manager.spec --distpath dist --workpath build/work` → `dist/스토어매니저.exe` 생성 확인(크기 기록).
- [ ] **Step 6:** exe 실행 → 창 열림, 가짜 모드에서 Task 7 Step 5 흐름 간단 재확인. **실제 모드로 전환하지 말 것.**
- [ ] **Step 7:** `build/사용안내.txt`: ① exe 실행 시 "Windows의 PC 보호" → 추가 정보 → 실행 ② 설정 → API 키 엑셀 불러오기 ③ 설정 → 내 IP 확인 → 네이버 커머스API센터 각 애플리케이션의 API 호출 IP에 등록 ④ 실제 연결 모드로 전환 → 동기화 ⑤ IP가 바뀌면 ③ 반복 ⑥ 데이터 위치 `%APPDATA%\StoreManager`.
