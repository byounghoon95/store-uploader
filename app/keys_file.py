"""keys.properties: 번호로 묶인 스토어 키. 값이 빈 번호는 건너뛴다.

    store1=무브on
    id1=Client ID
    secret1=Client Secret
"""
import re
from dataclasses import dataclass

from app import crypto, db


class KeyFileError(Exception):
    pass


@dataclass
class StoreKey:
    name: str
    client_id: str
    client_secret: str


def import_into(conn, keys: list[StoreKey], *, remove_others: bool = False) -> int:
    for k in keys:
        db.upsert_store(conn, k.name, k.client_id, crypto.protect(k.client_secret))
    if remove_others:
        db.remove_stores_except(conn, [k.name for k in keys])
    return len(keys)

TEMPLATE_COUNT = 38
_LINE = re.compile(r"^(store|id|secret)(\d+)$", re.IGNORECASE)


def template(count: int = TEMPLATE_COUNT) -> str:
    head = ("# 스토어 API 키. 번호마다 store(스토어명) / id(Client ID) / secret(Client Secret)을 적으세요.\n"
            "# 비워 둔 번호는 무시돼요. 모자라면 store39, id39, secret39 처럼 더 적으면 돼요.\n"
            "# 다 적었으면 프로그램 [설정] → [키 파일 업로드]로 올리세요.\n")
    return head + "".join(f"\nstore{n}=\nid{n}=\nsecret{n}=\n" for n in range(1, count + 1))


def decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise KeyFileError("파일 글자를 읽을 수 없어요. 메모장에서 UTF-8로 저장해 주세요.")


def parse_text(text: str) -> tuple[list[StoreKey], list[str]]:
    """(등록할 스토어, 문제 목록). 문제가 있어도 제대로 적힌 스토어는 등록한다."""
    groups: dict[int, dict] = {}
    problems = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line[0] in "#!":
            continue
        key, sep, value = line.partition("=")
        m = _LINE.match(key.strip())
        if not sep or not m:
            problems.append(f"{n}번째 줄을 알 수 없어요: storeN=, idN=, secretN= 형식으로 적어 주세요")
            continue
        groups.setdefault(int(m.group(2)), {})[m.group(1).lower()] = value.strip()
    keys = []
    for num in sorted(groups):
        g = groups[num]
        filled = {k for k in ("store", "id", "secret") if g.get(k)}
        if not filled:
            continue
        missing = {"store", "id", "secret"} - filled
        if missing:
            problems.append(f"{num}번: {', '.join(f'{k}{num}' for k in sorted(missing))} 값이 비어 있어요")
            continue
        keys.append(StoreKey(g["store"], g["id"], g["secret"]))
    return keys, problems


def save_template(folder):
    """folder/keys.properties 에 빈 양식 저장. 이미 있으면 덮어쓰지 않고 keys (2).properties 처럼."""
    from pathlib import Path
    folder = Path(folder)
    path, n = folder / "keys.properties", 2
    while path.exists():
        path, n = folder / f"keys ({n}).properties", n + 1
    path.write_text(template(), encoding="utf-8")
    return path
