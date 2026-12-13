# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_submodules, collect_all

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
wv_datas, wv_bins, wv_hidden = collect_all("webview")

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    binaries=wv_bins,
    datas=[(os.path.join(ROOT, "app", "web"), os.path.join("app", "web"))] + wv_datas,
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("app") + wv_hidden,
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="StoreManager",
    console=False,
    upx=False,
)
