"""Windows DPAPI: data is decryptable only by the same Windows user on the same PC."""
import ctypes
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


_crypt32 = ctypes.windll.crypt32
_kernel32 = ctypes.windll.kernel32
_ENTROPY = b"StoreManager.v1"


def _in(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _call(fn, data: bytes) -> bytes:
    src, _keep = _in(data)
    ent, _keep2 = _in(_ENTROPY)
    out = _Blob()
    if not fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
        raise OSError(ctypes.GetLastError(), "DPAPI 처리 실패")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


def protect(text: str) -> bytes:
    return _call(_crypt32.CryptProtectData, text.encode("utf-8"))


def unprotect(blob: bytes) -> str:
    return _call(_crypt32.CryptUnprotectData, bytes(blob)).decode("utf-8")
