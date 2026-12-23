"""🔒 Mã hoá khoá / mã lưu trên máy bằng Windows DPAPI (V282 · điều kiện 1).

- seal(text) → "dpapi:v1:<base64>": chỉ ĐÚNG tài khoản Windows đó trên ĐÚNG máy đó giải mã được. Chép tệp sang máy khác
  / tài khoản khác → không đọc được → phải cấp lại mã (đúng yêu cầu "đổi máy thì cấp lại mã").
- unseal(text): chuỗi đã mã hoá → giải; chuỗi thường (dữ liệu cũ) → trả nguyên để app tự chuyển sang mã hoá ở lần lưu.
  Giải mã lỗi (tệp chép từ máy khác) → "" + ghi cảnh báo (không làm sập app).
- Không phải Windows → giữ nguyên (app chỉ chạy máy chủ Windows).
- backup_once(path): trước lần chuyển đầu tiên, giữ bản sao ĐÃ MÃ HOÁ cả tệp (<tệp>.pre-dpapi.bak) — tự xoá sau 7 ngày.
Dùng ở: facebook.json, settings.json (*_api_key), mcp_server/token.txt, ngrok/token.txt, mcp/servers.json,
zalo/credentials.json, license.
"""
from __future__ import annotations

import base64
import logging
import os
import sys
import time
from pathlib import Path

log = logging.getLogger(__name__)
PREFIX = "dpapi:v1:"
ENTROPY = b"VideoAgent/secret-store/v1"
BACKUP_DAYS = 7


class SecretError(RuntimeError):
    pass


def available() -> bool:
    return sys.platform == "win32"


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _UI_FORBIDDEN = 0x1

    def _blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _call(fn, data: bytes) -> bytes:
        inp, keep1 = _blob(data)
        ent, keep2 = _blob(ENTROPY)
        out = _Blob()
        if fn is _crypt32.CryptProtectData:
            ok = fn(ctypes.byref(inp), "VideoAgent", ctypes.byref(ent), None, None, _UI_FORBIDDEN, ctypes.byref(out))
        else:
            ok = fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None, _UI_FORBIDDEN, ctypes.byref(out))
        if not ok:
            raise SecretError(f"DPAPI lỗi {ctypes.get_last_error()}")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))

    def protect(data: bytes) -> bytes:
        return _call(_crypt32.CryptProtectData, data)

    def unprotect(data: bytes) -> bytes:
        return _call(_crypt32.CryptUnprotectData, data)
else:  # pragma: no cover — app chỉ chạy Windows
    def protect(data: bytes) -> bytes:
        return data

    def unprotect(data: bytes) -> bytes:
        return data


def is_sealed(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def seal(value):
    """Chuỗi thường → chuỗi đã mã hoá. Chuỗi rỗng / đã mã hoá / không phải chuỗi → giữ nguyên."""
    if not isinstance(value, str) or not value or is_sealed(value) or not available():
        return value
    return PREFIX + base64.b64encode(protect(value.encode("utf-8"))).decode("ascii")


def unseal(value):
    if not is_sealed(value):
        return value
    try:
        return unprotect(base64.b64decode(value[len(PREFIX):])).decode("utf-8")
    except (SecretError, ValueError, UnicodeDecodeError) as exc:
        log.warning("Không giải mã được 1 khoá đã lưu (tệp chép từ máy / tài khoản Windows khác?): %s", exc)
        return ""


# ------------------------------------------------------------------ tệp chỉ chứa 1 mã (token.txt…)
def read_text(path: Path, encoding: str = "utf-8-sig") -> tuple[str, bool]:
    """(mã đã giải, tệp còn ở dạng chữ thường?)"""
    raw = path.read_text(encoding).strip()
    return unseal(raw), bool(raw) and not is_sealed(raw) and available()


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(seal(value) if value else "", "utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


# ------------------------------------------------------------------ dict / JSON
def seal_tree(data, should) -> object:
    """Bản sao của data, mã hoá mọi chuỗi mà should(đường_dẫn_khoá) = True. Đường dẫn: tuple tên khoá (danh sách = "[]")."""
    def walk(node, path):
        if isinstance(node, dict):
            return {k: (seal(v) if isinstance(v, str) and should(path + (k,)) else walk(v, path + (k,))) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, path + ("[]",)) for v in node]
        return node
    return walk(data, ())


def unseal_tree(data) -> tuple[object, bool]:
    """(bản sao đã giải mọi chuỗi mã hoá, có chuỗi nào đã mã hoá không)."""
    found = [False]

    def walk(node):
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        if is_sealed(node):
            found[0] = True
            return unseal(node)
        return node
    return walk(data), found[0]


def has_plain(data, should) -> bool:
    """Còn chuỗi cần mã hoá mà đang ở dạng chữ thường không (→ cần chuyển)."""
    hit = [False]

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) and v and not is_sealed(v) and should(path + (k,)):
                    hit[0] = True
                else:
                    walk(v, path + (k,))
        elif isinstance(node, list):
            for v in node:
                walk(v, path + ("[]",))
    walk(data, ())
    return hit[0] and available()


def backup_once(path: Path) -> None:
    """Trước lần chuyển sang mã hoá: giữ bản sao ĐÃ MÃ HOÁ cả tệp 7 ngày (khôi phục được nếu chuyển lỗi)."""
    bak = path.with_name(path.name + ".pre-dpapi.bak")
    try:
        if not bak.exists() and path.is_file() and available():
            bak.write_bytes(protect(path.read_bytes()))
    except (OSError, SecretError):
        log.warning("Không tạo được bản sao trước khi mã hoá %s", path.name, exc_info=True)


def prune_backups(folder: Path) -> None:
    cut = time.time() - BACKUP_DAYS * 86400
    try:
        for bak in folder.glob("*.pre-dpapi.bak"):
            if bak.stat().st_mtime < cut:
                bak.unlink(missing_ok=True)
    except OSError:
        pass
