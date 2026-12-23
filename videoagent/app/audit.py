"""📜 Nhật ký thao tác chung — ghi ra tệp, tắt app không mất, không xoá được từ giao diện.

DATA_DIR/audit/YYYY-MM.jsonl — mỗi dòng 1 thao tác: {at, who, via, ip, action, target, detail, ok, error, prev, h}.
- who: tài khoản web đã bấm (users.current()) · "Máy chủ (<tên Windows>)" khi bấm trên cửa sổ app ·
  tên nơi gọi MCP (Claude Code / Codex) · "tác vụ nền" khi việc chạy tự động (lịch đăng, Canvas…).
- Chuỗi băm: h = sha256(prev + nội dung dòng); prev = h của dòng trước → sửa / xoá dòng giữa chừng bị phát hiện (verify).
- Tham số được che: khoá có chữ token / password / secret… → "***"; lệnh đăng nhập / đổi mật khẩu: che mọi chuỗi.
Ghi: Api (lệnh đăng bài / quảng cáo / tốn lượt / xoá / quản trị — app/api/__init__.py), phần lõi quảng cáo
(facebook_ads.py), đăng nhập Giao diện Web (web_access.py).
"""
from __future__ import annotations

import getpass
import hashlib
import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

SECRET_KEY = re.compile(r"token|password|passwd|secret|cookie|api_?key|credential|authorization", re.I)
SECRET_CALL = re.compile(r"password|passwd|token|secret|login|credential|api_?key", re.I)  # lệnh mà mọi chuỗi là bí mật
_LOCK = threading.RLock()
_ctx = threading.local()  # người thao tác riêng cho luồng (MCP, tác vụ nền)
_last: dict[str, str] = {}  # tệp → h của dòng cuối


def audit_dir() -> Path:
    from .paths import DATA_DIR

    d = DATA_DIR / "audit"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _month(month: str = "") -> str:
    return month if re.fullmatch(r"\d{4}-\d{2}", month or "") else f"{datetime.now():%Y-%m}"


# ------------------------------------------------------------------ ai đang thao tác
class actor:
    """with audit.actor("Codex", "mcp"): … — đặt người thao tác cho luồng hiện tại (MCP / tác vụ nền)."""

    def __init__(self, who: str, via: str = "") -> None:
        self.who, self.via = who, via

    def __enter__(self):
        self.prev = getattr(_ctx, "actor", None)
        _ctx.actor = (self.who, self.via)
        return self

    def __exit__(self, *exc):
        _ctx.actor = self.prev
        return False


def who() -> tuple[str, str, str]:
    """(người, kênh, ip) của thao tác hiện tại. kênh: web | app | mcp | auto."""
    from . import users

    u = users.current()
    if u:
        return u.get("username") or "?", "web", str(getattr(_ctx, "ip", "") or "")
    a = getattr(_ctx, "actor", None)
    if a:
        return a[0], a[1] or "mcp", ""
    if getattr(users._ctx, "host", False):
        try:
            return f"Máy chủ ({getpass.getuser()})", "app", ""
        except Exception:  # noqa: BLE001
            return "Máy chủ", "app", ""
    owner = getattr(users._ctx, "owner", None)
    return (f"tác vụ nền ({owner})" if owner else "tác vụ nền"), "auto", ""


def who_label() -> str:
    name, via, _ = who()
    return f"{name} (web)" if via == "web" else name


# ------------------------------------------------------------------ che dữ liệu
def mask(data, depth: int = 0):
    if depth > 6:
        return "…"
    if isinstance(data, dict):
        return {str(k): ("***" if SECRET_KEY.search(str(k)) else mask(v, depth + 1)) for k, v in list(data.items())[:40]}
    if isinstance(data, (list, tuple)):
        return [mask(v, depth + 1) for v in list(data)[:20]]
    if isinstance(data, str):
        return data if len(data) <= 300 else data[:300] + "…"
    if isinstance(data, (int, float, bool)) or data is None:
        return data
    return str(data)[:120]


def call_detail(name: str, args, kwargs) -> dict:
    if SECRET_CALL.search(name):
        def hide(v):
            return "***" if isinstance(v, str) else mask(v)
        return {"args": [hide(a) for a in args], "kwargs": {k: hide(v) for k, v in (kwargs or {}).items()}}
    out = {"args": mask(list(args))}
    if kwargs:
        out["kwargs"] = mask(kwargs)
    return out


# ------------------------------------------------------------------ ghi / đọc
def _tail_hash(f: Path) -> str:
    if f.name in _last:
        return _last[f.name]
    h = ""
    if f.is_file():
        try:
            with open(f, "rb") as fh:
                fh.seek(0, 2)
                fh.seek(max(0, fh.tell() - 65536))
                lines = [x for x in fh.read().splitlines() if x.strip()]
            if lines:
                h = json.loads(lines[-1]).get("h", "")
        except (OSError, ValueError):
            h = ""
    _last[f.name] = h
    return h


def _digest(prev: str, row: dict) -> str:
    body = json.dumps({k: v for k, v in row.items() if k != "h"}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256((prev + body).encode("utf-8")).hexdigest()


def record(action: str, target: str = "", detail=None, ok: bool = True, error: str = "",
           who_name: str = "", via: str = "", ip: str = "") -> None:
    """Ghi 1 dòng. Không bao giờ ném lỗi (nhật ký hỏng không làm hỏng thao tác)."""
    try:
        name, kv, kip = who()
        with _LOCK:
            f = audit_dir() / f"{_month()}.jsonl"
            prev = _tail_hash(f)
            row = {"at": datetime.now().isoformat(timespec="seconds"), "who": who_name or name, "via": via or kv,
                   "ip": ip or kip, "action": str(action)[:80], "target": str(target or "")[:200],
                   "detail": mask(detail) if detail else None, "ok": bool(ok), "error": str(error or "")[:300],
                   "prev": prev}
            row["h"] = _digest(prev, row)
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            _last[f.name] = row["h"]
    except Exception:  # noqa: BLE001
        log.warning("Không ghi được nhật ký thao tác", exc_info=True)


def months() -> list[str]:
    return sorted((p.stem for p in audit_dir().glob("*.jsonl")), reverse=True)


def _rows(month: str) -> list[dict]:
    f = audit_dir() / f"{_month(month)}.jsonl"
    if not f.is_file():
        return []
    out = []
    for line in f.read_text("utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def read(month: str = "", user: str = "", query: str = "", kind: str = "", limit: int = 500) -> list[dict]:
    """Dòng mới nhất trước. kind: publish | ads | spend | admin | login | fail (chỉ lỗi)."""
    q = (query or "").lower()
    limit = max(1, min(5000, int(limit or 500)))
    out = []
    for r in reversed(_rows(month)):
        if user and r.get("who") != user:
            continue
        if kind and not _kind_ok(r, kind):
            continue
        if q and q not in json.dumps(r, ensure_ascii=False).lower():
            continue
        out.append({k: v for k, v in r.items() if k not in ("prev", "h")})
        if len(out) >= limit:
            break
    return out


def _kind_ok(r: dict, kind: str) -> bool:
    from . import users

    a = r.get("action", "")
    if kind == "fail":
        return not r.get("ok")
    if kind == "login":
        return a.startswith(("web_login", "web_logout"))
    if kind == "ads":
        return a.startswith(("ads_", "adreq_", "adbot_", "ad_spend", "meta_", "admin_spend"))
    if kind == "publish":
        return a in users.PUBLISH or a.startswith(("post_", "fb_post", "fb_page_post", "page_post", "admin_post"))
    if kind == "spend":
        return a in users.SPEND
    if kind == "admin":
        return users.is_admin_only(a)
    return True


def verify(month: str = "") -> dict:
    """Kiểm chuỗi băm của 1 tháng: {ok, lines, broken_at (số dòng, từ 1) | None}."""
    month = _month(month)
    f = audit_dir() / f"{month}.jsonl"
    prev, n = "", 0
    if f.is_file():
        for n, line in enumerate((x for x in f.read_text("utf-8", errors="replace").splitlines() if x.strip()), 1):
            try:
                row = json.loads(line)
            except ValueError:
                return {"ok": False, "lines": n, "broken_at": n, "month": month}
            if row.get("prev") != prev or row.get("h") != _digest(prev, row):
                return {"ok": False, "lines": n, "broken_at": n, "month": month}
            prev = row["h"]
    return {"ok": True, "lines": n, "broken_at": None, "month": month}


def to_csv(rows: list[dict]) -> str:
    import csv
    import io

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Thời điểm", "Người thao tác", "Kênh", "IP", "Thao tác", "Đối tượng", "Kết quả", "Lỗi", "Chi tiết"])
    for r in rows:
        w.writerow([r.get("at"), r.get("who"), r.get("via"), r.get("ip"), r.get("action"), r.get("target"),
                    "OK" if r.get("ok") else "Lỗi", r.get("error"),
                    json.dumps(r.get("detail"), ensure_ascii=False) if r.get("detail") else ""])
    return "\ufeff" + buf.getvalue()
