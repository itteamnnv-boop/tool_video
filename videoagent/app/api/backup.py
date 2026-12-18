"""API · 💾 sao lưu / khôi phục Canvas, Grok Canvas, Workflow (dùng chung cho canvas_* / fcanvas_* / wf_*)."""
from pathlib import Path

import webview

from .. import osutil, users
from ..config import settings

from .common import _fail, _ok

SCREEN_OF = {"canvas": "canvas", "fcanvas": "fcanvas", "workflow": "workflow"}


def canvases(api) -> dict:
    base = getattr(api, "_api", api)  # màn Grok Canvas gọi qua _FlowCanvasView
    return {"canvas": base._canvas, "fcanvas": base._fcanvas}


def allowed_types() -> set:
    """Loại dữ liệu người đang dùng được phép (theo quyền màn của tài khoản web; cửa sổ app / Quản trị: mọi loại)."""
    u = users.current()
    p = users.perms(u)
    if not u or p["admin"]:
        return set(SCREEN_OF)
    return {t for t, scr in SCREEN_OF.items() if scr in p["screens"]}


def deliver(api, label: str, entries: list, results: bool = True) -> dict:
    """Gói entries thành .zip → web: trình duyệt tải về; cửa sổ app: hộp thoại Lưu."""
    from .. import board_backup as bb

    try:
        allowed = allowed_types()
        entries = [e for e in entries if e[0] in allowed]
        if osutil.in_web():
            dest = bb.build(bb.staging_path(settings, label), entries, canvases(api), bool(results))
            osutil.offer(dest)
            return _ok(path="", web=True, name=dest.name, count=len(entries))
        save_dialog = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        default = bb.staging_path(settings, label).name
        result = api._window.create_file_dialog(save_dialog, save_filename=default, file_types=("Bản sao lưu (*.zip)",))
        if not result:
            return _ok(path="")
        dest = Path(result if isinstance(result, str) else result[0])
        if dest.suffix.lower() != ".zip":
            dest = dest.with_suffix(".zip")
        bb.build(dest, entries, canvases(api), bool(results))
        return _ok(path=str(dest), count=len(entries))
    except Exception as exc:  # noqa: BLE001 — BackupError, OSError, CanvasError / WorkflowError (mục không còn)
        return _fail(exc)


def restore(api) -> dict:
    """Chọn tệp .zip (web: tải lên) → khôi phục vào không gian đang dùng (luôn tạo mục mới)."""
    from .. import board_backup as bb

    files = api.pick_files("backup")
    if not files:
        return _ok(done=[], note="")
    try:
        allowed = allowed_types()
        done = bb.restore(files[0], canvases(api), types=allowed)
    except Exception as exc:  # noqa: BLE001 — BackupError, tệp hỏng, thiếu chỗ ghi
        return _fail(exc)
    return _ok(done=done, note=bb.summary(done))
