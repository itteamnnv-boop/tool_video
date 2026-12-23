"""💰 Duyệt chi quảng cáo — chặn ở PHẦN LÕI (facebook_ads.AdsManager), mọi đường gọi đều qua đây.

Quy tắc (V282 · điều kiện 2):
- Mọi lệnh làm TIÊU TIỀN — bật quảng cáo (status ACTIVE), tăng ngân sách — KHÔNG chạy ngay mà thành 1 YÊU CẦU DUYỆT CHI.
  Tạo quảng cáo "chạy ngay / theo lịch" → tạo ở trạng thái TẠM DỪNG + yêu cầu bật.
- Chỉ Quản trị (tài khoản web vai Quản trị hoặc người ngồi ở cửa sổ app trên máy chủ) duyệt được; MCP không duyệt được.
  Duyệt xong app mới gửi lệnh bật / đổi ngân sách lên Meta (trong khối _Approved).
- Trần ngân sách: ads_daily_cap (VND/ngày, mặc định 1.000.000) — vượt trần bị từ chối ngay, cả khi tạo tạm dừng.
- Công tắc ads_spend_lock ("Chỉ tạo tạm dừng — khoá chi"): bật thì không duyệt được yêu cầu nào.
- Giảm ngân sách / tắt quảng cáo (bớt tiêu tiền) chạy ngay, vẫn ghi nhật ký.
Lưu: DATA_DIR/ad_spend/requests.json — [{id, kind: activate|budget, targets, account_id, amount, currency, label,
by, via, at, status: pending|approved|rejected|expired|error, decided_by, decided_at, note, origin, result}].
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timedelta

from . import audit

log = logging.getLogger(__name__)
STATUS = {"pending": "Chờ duyệt chi", "approved": "Đã duyệt — đã chạy", "rejected": "Từ chối", "expired": "Hết hạn",
          "error": "Đã duyệt nhưng Meta báo lỗi"}
EXPIRE_HOURS = 72
DEFAULT_CAP = 1_000_000  # VND / ngày
_LOCK = threading.RLock()
_ctx = threading.local()
_state: dict = {"ads": None, "emit": None, "listeners": {}}


class SpendError(RuntimeError):
    pass


# ------------------------------------------------------------------ khối "đã duyệt" (chỉ decide() mở)
class _Approved:
    def __enter__(self):
        self.prev = getattr(_ctx, "ok", False)
        _ctx.ok = True

    def __exit__(self, *exc):
        _ctx.ok = self.prev
        return False


def approved() -> bool:
    return bool(getattr(_ctx, "ok", False))


def bind(ads, emit=None) -> None:
    _state["ads"], _state["emit"] = ads, emit


def listen(kind: str, fn) -> None:
    """fn(request) gọi sau khi yêu cầu có origin.kind = kind được duyệt / từ chối (cập nhật bản kế hoạch QC…)."""
    _state["listeners"][kind] = fn


def _emit() -> None:
    try:
        if _state["emit"]:
            _state["emit"]("ad_spend_changed", {"pending": len(pending())})
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ cấu hình
def _settings():
    from .config import settings

    return settings


def cap() -> int:
    v = _settings().get("ads_daily_cap")
    try:
        return max(0, int(DEFAULT_CAP if v in (None, "") else v))
    except (TypeError, ValueError):
        return DEFAULT_CAP


def locked() -> bool:
    return bool(_settings().get("ads_spend_lock"))


def vnd(x) -> str:
    return f"{float(x or 0):,.0f}".replace(",", ".") + "đ"


def check_cap(amount, currency: str) -> None:
    """Ngân sách/ngày (đơn vị tiền chính, VD đồng) vượt trần → lỗi. Trần tính bằng VND (0 = không giới hạn)."""
    from .facebook import FacebookError

    limit = cap()
    if not limit:
        return
    if (currency or "").upper() != "VND":
        raise FacebookError(f"Trần ngân sách tính bằng VND — tài khoản này dùng {currency or '?'}, app không tự quy đổi")
    if float(amount) > limit:
        raise FacebookError(f"Ngân sách {vnd(amount)}/ngày vượt trần {vnd(limit)}/ngày do Quản trị đặt")


def can_decide() -> bool:
    from . import users

    u = users.current()
    if u is not None:
        return bool(users.perms(u)["admin"])
    if getattr(audit._ctx, "actor", None):  # MCP / tác vụ nền
        return False
    return bool(getattr(users._ctx, "host", False))  # người ngồi ở cửa sổ app trên máy chủ


# ------------------------------------------------------------------ lưu trữ
def _file():
    from .paths import DATA_DIR

    d = DATA_DIR / "ad_spend"
    d.mkdir(parents=True, exist_ok=True)
    return d / "requests.json"


def _load() -> list:
    from .util import read_json

    f = _file()
    try:
        data = read_json(f) if f.is_file() else []
    except (OSError, ValueError):
        data = []
    return data if isinstance(data, list) else []


def _save(rows: list) -> None:
    from .util import write_json

    write_json(_file(), rows[-500:])


def _expire(rows: list) -> bool:
    changed, limit = False, datetime.now() - timedelta(hours=EXPIRE_HOURS)
    for r in rows:
        if r["status"] == "pending" and datetime.fromisoformat(r["at"]) < limit:
            r.update(status="expired", decided_at=datetime.now().isoformat(timespec="seconds"))
            changed = True
    return changed


def list_all(limit: int = 200) -> list:
    with _LOCK:
        rows = _load()
        if _expire(rows):
            _save(rows)
    return [dict(r, status_label=STATUS.get(r["status"], r["status"])) for r in reversed(rows)][:limit]


def pending() -> list:
    return [r for r in list_all() if r["status"] == "pending"]


def request(kind: str, targets: list, label: str, account_id: str = "", amount=None, currency: str = "",
            origin: dict | None = None) -> dict:
    """Tạo yêu cầu duyệt chi (trùng yêu cầu đang chờ cùng loại + đối tượng → cập nhật, không nhân đôi)."""
    from . import users

    targets = [str(t) for t in targets if t]
    name, via, _ = audit.who()
    origin = dict(origin or {})
    origin.setdefault("space", users.space())
    with _LOCK:
        rows = _load()
        _expire(rows)
        req = next((r for r in rows if r["status"] == "pending" and r["kind"] == kind and r["targets"] == targets), None)
        if req is not None:
            req.update(amount=amount, label=label[:300], by=name, via=via, origin=origin,
                       at=datetime.now().isoformat(timespec="seconds"))
        else:
            req = {"id": "sp_" + uuid.uuid4().hex[:10], "kind": kind, "targets": targets, "account_id": account_id,
                   "amount": amount, "currency": currency, "label": label[:300], "by": name, "via": via,
                   "at": datetime.now().isoformat(timespec="seconds"), "status": "pending", "decided_by": "",
                   "decided_at": "", "note": "", "origin": origin, "result": ""}
            rows.append(req)
        _save(rows)
    audit.record("ad_spend_request", ",".join(targets), {"id": req["id"], "kind": kind, "amount": amount,
                                                         "currency": currency, "label": label})
    _emit()
    return dict(req)


def pending_result(req: dict, **extra) -> dict:
    """Kết quả trả về nơi gọi khi lệnh tiêu tiền đã chuyển thành yêu cầu duyệt chi."""
    return {**extra, "pending_spend": req["id"], "status": "PENDING_APPROVAL",
            "message": f"Đã gửi yêu cầu duyệt chi ({req['label']}) — chờ Quản trị duyệt ở mục “Duyệt chi & Nhật ký”"}


def decide(rid: str, ok: bool, note: str = "") -> dict:
    """Quản trị duyệt / từ chối. Duyệt → kiểm khoá chi + trần lần nữa rồi mới gửi lệnh lên Meta."""
    from .facebook import FacebookError

    if not can_decide():
        raise SpendError("Chỉ Quản trị duyệt chi quảng cáo được")
    with _LOCK:
        rows = _load()
        _expire(rows)
        req = next((r for r in rows if r["id"] == rid), None)
        if req is None:
            raise SpendError("Không tìm thấy yêu cầu")
        if req["status"] != "pending":
            raise SpendError(f"Yêu cầu đã ở trạng thái “{STATUS.get(req['status'], req['status'])}”")
        if ok and locked():
            raise SpendError("Đang bật “Chỉ tạo tạm dừng — khoá chi”: tắt công tắc này trước khi duyệt")
        req.update(decided_by=audit.who_label(), decided_at=datetime.now().isoformat(timespec="seconds"),
                   note=str(note or "")[:300])
        if not ok:
            req["status"] = "rejected"
        else:
            ads = _state["ads"]
            try:
                if ads is None:
                    raise FacebookError("Chưa nối dịch vụ quảng cáo")
                with _Approved():
                    if req["kind"] == "activate":
                        for t in req["targets"]:
                            ads.set_status(t, "ACTIVE")
                        req["result"] = "Đã bật quảng cáo"
                    elif req["kind"] == "budget":
                        check_cap(req["amount"], req["currency"])
                        ads.set_budget(req["account_id"], req["targets"][0], req["amount"])
                        req["result"] = f"Đã đổi ngân sách: {vnd(req['amount'])}/ngày"
                    else:
                        raise FacebookError("Loại yêu cầu không hợp lệ")
                req["status"] = "approved"
            except FacebookError as exc:
                req["status"], req["result"] = "error", str(exc)[:300]
        _save(rows)
    audit.record("admin_spend_decide", ",".join(req["targets"]),
                 {"id": rid, "ok": bool(ok), "kind": req["kind"], "amount": req.get("amount"),
                  "requested_by": req["by"], "note": note},
                 ok=req["status"] != "error", error=req["result"] if req["status"] == "error" else "")
    fn = _state["listeners"].get((req.get("origin") or {}).get("kind"))
    if fn:
        try:
            fn(dict(req))
        except Exception:  # noqa: BLE001
            log.warning("cập nhật nơi gửi yêu cầu duyệt chi lỗi", exc_info=True)
    _emit()
    return dict(req, status_label=STATUS.get(req["status"], req["status"]))
