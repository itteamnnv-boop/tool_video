"""Thao tác phụ thuộc hệ điều hành (Windows / macOS / Linux): mở file / thư mục, hiện file trong Explorer / Finder,
dừng cả cây tiến trình."""
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# 🌐 lệnh đến từ Giao diện Web (app/web_access.py đặt cờ cho luồng đang xử lý): không mở Explorer / Finder trên máy
# chủ (người dùng đang ở máy khác) — chỉ ghi lại để báo cho trình duyệt
_ctx = threading.local()


def in_web() -> bool:
    """Lệnh đang chạy đến từ Giao diện Web (người dùng ở máy khác)."""
    return bool(getattr(_ctx, "web", False))


def _web_skip(path, how: str = "open") -> bool:
    if getattr(_ctx, "web", False):
        _ctx.skipped = str(path)
        offers = getattr(_ctx, "offers", None)
        if offers is not None:
            offers.append((how, str(path)))  # → trình duyệt tải tệp về / mở hộp "Tệp trong thư mục"
        return True
    return False


class NeedPick(BaseException):  # BaseException: không bị "except Exception" của hàm API nuốt mất
    """🌐 Lệnh từ web cần người dùng chọn tệp: máy chủ không mở hộp chọn tệp (người dùng ở máy khác) → báo trình duyệt
    mở hộp chọn tệp của trình duyệt, tải tệp lên rồi gọi lại đúng lệnh này kèm danh sách tệp (picked_files)."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def picked_files(kind: str) -> list:
    """Tệp trình duyệt đã tải lên cho lệnh web đang chạy; chưa có → NeedPick (trình duyệt chọn rồi gọi lại)."""
    picked = getattr(_ctx, "picked", None)
    if picked is None:
        raise NeedPick(kind)
    return list(picked)


def offer(path) -> None:
    """🌐 Đưa 1 tệp cho trình duyệt tải về (thay hộp thoại Lưu của Windows)."""
    _web_skip(path, "save")


def open_path(path) -> None:
    """Mở file / thư mục bằng ứng dụng mặc định (Explorer, Finder…)."""
    if _web_skip(path):
        return
    path = str(path)
    if IS_WIN:
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["open" if IS_MAC else "xdg-open", path])


def reveal(path) -> None:
    """Mở thư mục chứa file và chọn sẵn file đó."""
    if _web_skip(path, "reveal"):
        return
    path = Path(path)
    if IS_WIN:
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif IS_MAC:
        subprocess.Popen(["open", "-R", str(path)])
    else:
        open_path(path.parent if path.is_file() else path)


def kill_tree(proc: subprocess.Popen) -> None:
    """Dừng tiến trình và mọi tiến trình con của nó (Node, Chrome… do nó mở)."""
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
        return
    try:  # macOS / Linux: tiến trình con được mở với start_new_session=True → dừng cả nhóm
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        proc.kill()
