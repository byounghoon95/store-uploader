"""화면 미리보기: 네이버 대신 목업 상품으로 프로그램을 띄운다. (개발용, exe에는 안 들어감)

    python demo.py

- 데이터는 .demo 폴더에 따로 저장 → 실제 데이터와 섞이지 않음
- 스토어는 keys.properties.example(가짜 값)의 스토어를 시작할 때 등록 (설정에서 다른 파일을 올려 봐도 됨)
- 동기화·가격 수정·삭제 모두 목업에만 적용, 네이버 호출 없음
"""
import os
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ["STORE_MANAGER_HOME"] = str(ROOT / ".demo")
sys.path.insert(0, str(ROOT))

import app.naver as naver  # noqa: E402
from app import config  # noqa: E402
from app.naver.base import ProductOption  # noqa: E402
from tests.fake_naver import FakeNaverClient  # noqa: E402


class DemoClient(FakeNaverClient):
    """목업 상품에 사진 주소를 붙이고, 진행 바가 보이게 조금 느리게."""

    def __init__(self, name):
        # 테스트스토어2는 "IP 미등록" 실패를 흉내 → 실패한 스토어가 화면에 어떻게 보이는지 확인용
        super().__init__(name, delay=0.08, fail_kind="ip" if name == "테스트스토어2" else None)
        self._products = [replace(p, image_url=f"https://picsum.photos/seed/{p.origin_no}/600") for p in self._products]
        self._options = {no: [ProductOption(o.name, o.price, f"https://picsum.photos/seed/{no}-{j}/600")
                              for j, o in enumerate(opts)] for no, opts in self._options.items()}


naver._build = lambda store: DemoClient(store["name"])
config.mark_cleaned()  # 데모 데이터는 지우지 않게

from app import db, keys_file  # noqa: E402
_conn = db.connect()
if not db.list_stores(_conn):
    keys, _ = keys_file.parse_text((ROOT / "keys.properties.example").read_text(encoding="utf-8"))
    keys_file.import_into(_conn, keys)
_conn.close()

from app.__main__ import main  # noqa: E402

main()
