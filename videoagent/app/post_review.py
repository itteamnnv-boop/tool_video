"""📝 Duyệt bài đăng Fanpage (V282 · điều kiện 3) — chặn ở PHẦN LÕI (FacebookManager.post_*), mọi đường đăng đều qua đây.

Quy tắc:
- post_review_all (mặc định BẬT): MỌI Fanpage phải được Quản trị duyệt trước khi bài lên Facebook. post_review_off = danh
  sách page Quản trị cho miễn duyệt (page thử nghiệm).
- Chỉ Quản trị duyệt được: tài khoản web vai Quản trị, hoặc người ngồi ở cửa sổ app trên máy chủ. MCP (Claude / Codex),
  tác vụ nền (Workflow / Canvas tự đăng, Chiến dịch, bộ hẹn giờ) và người dùng thường KHÔNG duyệt được → bài thành
  "Chờ duyệt" trong Quản lý bài đăng của người đó, Quản trị duyệt ở màn Duyệt & Nhật ký.
- Bài lên lịch được duyệt lưu approved_by — tới giờ bộ hẹn giờ đăng trong khối approved_as(approved_by). Sửa nội dung bài
  đã duyệt bởi người không duyệt được → bài quay lại Chờ duyệt.
- Mỗi lần bài thật sự gửi lên Facebook ghi 1 dòng nhật ký "fb_page_post" (ai duyệt, đăng kiểu gì).
"""
from __future__ import annotations

import threading

from . import audit
from .facebook import FacebookError

_ctx = threading.local()
_state: dict = {"notify": None}
HOW = {"direct": "Quản trị tự đăng", "approve": "Quản trị duyệt", "schedule": "Đăng theo lịch đã duyệt",
       "mcp": "Claude / Codex duyệt qua MCP"}


class ReviewRequired(FacebookError):
    """Bài cần Quản trị duyệt — bên gọi chuyển bài sang Chờ duyệt (không coi là lỗi)."""


def _settings():
    from .config import settings

    return settings


def review_all() -> bool:
    v = _settings().get("post_review_all")
    return True if v is None else bool(v)


def exempt() -> set[str]:
    return {str(x) for x in (_settings().get("post_review_off") or []) if x}


def required(page_id) -> bool:
    return review_all() and str(page_id or "") not in exempt()


def any_required(page_ids) -> bool:
    return any(required(p) for p in page_ids or [])


def approver() -> bool:
    """Người đang thao tác có QUYỀN duyệt không (Quản trị web / cửa sổ app trên máy chủ; không phải MCP / việc nền)."""
    from . import ad_spend

    return ad_spend.can_decide()


def can_publish() -> bool:
    """Được gửi bài lên Facebook ngay: đang trong khối đã duyệt, hoặc chính người thao tác là Quản trị."""
    return bool(getattr(_ctx, "by", None)) or approver()


class approved_as:
    """with approved_as("admin (web)", "approve"): … — bài trong khối này đã được duyệt, FacebookManager cho đăng."""

    def __init__(self, by: str, how: str = "approve") -> None:
        self.by, self.how = by or "?", how if how in HOW else "approve"

    def __enter__(self):
        self.prev = (getattr(_ctx, "by", None), getattr(_ctx, "how", None))
        _ctx.by, _ctx.how = self.by, self.how
        return self

    def __exit__(self, *exc):
        _ctx.by, _ctx.how = self.prev
        return False


def approved_by() -> str:
    return str(getattr(_ctx, "by", None) or "")


def check(page_id) -> tuple[str, str]:
    """Page cần duyệt mà chưa duyệt → ReviewRequired. Được đăng → (người duyệt, kiểu) — ("", "") = page miễn duyệt."""
    by, how = approved_by(), str(getattr(_ctx, "how", None) or "")
    if required(page_id) and not by:
        if not approver():
            raise ReviewRequired("Bài đăng lên Fanpage cần Quản trị duyệt — đã chuyển vào Chờ duyệt")
        by, how = audit.who_label(), "direct"
    return by, how


def guarded(kind: str):
    """Bọc FacebookManager.post_*: kiểm duyệt trước khi gọi Graph API, ghi nhật ký sau (thành công / lỗi).
    post_album 1 ảnh gọi lại self.post → chỉ lớp ngoài cùng kiểm + ghi."""
    import functools

    def deco(fn):
        @functools.wraps(fn)
        def wrap(self, page_id, *args, **kwargs):
            if getattr(_ctx, "inside", False):
                return fn(self, page_id, *args, **kwargs)
            by, how = check(page_id)
            _ctx.inside = True
            try:
                res = fn(self, page_id, *args, **kwargs)
            except Exception as exc:
                _log(page_id, kind, "", by, how, False, str(exc))
                raise
            finally:
                _ctx.inside = False
            _log(page_id, kind, (res or {}).get("page", ""), by, how, True, "", res)
            return res
        return wrap
    return deco


def _log(page_id, kind, page, by, how, ok, error, res=None) -> None:
    detail = {"page_id": str(page_id), "kind": kind, "approved_by": by,
              "how": HOW.get(how, "") if by else "Page miễn duyệt", "url": (res or {}).get("url", ""),
              "scheduled": bool((res or {}).get("scheduled"))}
    audit.record("fb_page_post", page or str(page_id), detail, ok=ok, error=error[:300],
                 who_name=by if how in ("direct", "approve") else "")


def bind(notify) -> None:
    """notify(): báo mọi Quản trị đang mở app / web cập nhật số bài chờ duyệt (không kèm nội dung bài)."""
    _state["notify"] = notify


def changed() -> None:
    try:
        if _state["notify"]:
            _state["notify"]()
    except Exception:  # noqa: BLE001 — thông báo lỗi không làm hỏng thao tác
        pass


def config() -> dict:
    return {"all": review_all(), "off": sorted(exempt())}
