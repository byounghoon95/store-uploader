import json
import os
from pathlib import Path

def data_dir() -> Path:
    home = os.environ.get("STORE_MANAGER_HOME")
    if home:
        path = Path(home)
    else:
        base = os.environ.get("APPDATA") or str(Path.home())
        path = Path(base) / "StoreManager"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _settings_path() -> Path:
    return data_dir() / "settings.json"


def _load() -> dict:
    try:
        return json.loads(_settings_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def needs_fake_cleanup() -> bool:
    """예전 버전의 가짜 데이터 모드로 받은 상품이 남아 있을 수 있으면 True."""
    return _load().get("mode") != "real"


def mark_cleaned() -> None:
    settings = _load()
    settings["mode"] = "real"
    _settings_path().write_text(json.dumps(settings), encoding="utf-8")
