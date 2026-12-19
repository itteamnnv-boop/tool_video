"""Dùng chung cho các nhóm API: logger, khuôn trả về cho JS ({ok: true, …} / {ok: false, error})."""
import logging

log = logging.getLogger("app.api")  # giữ tên logger cũ


def _ok(**data) -> dict:
    return {"ok": True, **data}


def _fail(exc: Exception) -> dict:
    if isinstance(exc, UnicodeError):  # lỗi mã hoá ký tự là lỗi của app (không phải người dùng) → ghi đủ traceback để sửa
        log.error("Lỗi mã hoá ký tự: %s", exc, exc_info=exc)
    return {"ok": False, "error": str(exc)}

