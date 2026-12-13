import socket
import sys

from app import __main__ as main
from app.api import web_dir


def test_find_free_port():
    port = main.find_free_port()
    s = socket.socket()
    s.bind(("127.0.0.1", port))
    s.close()


def test_web_dir_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert web_dir() == tmp_path / "app" / "web"
