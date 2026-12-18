"""⟳ Khởi động lại ứng dụng: mở 1 bản mới ở chế độ CHỜ (--restart-wait <pid bản cũ>) rồi đóng bản hiện tại như bấm ✕
(atexit: tắt cổng MCP, đóng phiên Claude…). Bản mới chờ bản cũ thoát hẳn (tối đa 20 giây) mới mở cửa sổ — tránh tranh
cổng MCP / profile Chrome / file dữ liệu. Chạy được bản build (VideoAgent.exe, .app) lẫn mã nguồn (python main.py)."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

WAIT_SECONDS = 20


def relaunch_command(pid: int | None = None) -> list[str]:
    """Lệnh mở bản mới: bản build → chính file chạy; mã nguồn → python main.py (cùng trình Python đang chạy)."""
    pid = os.getpid() if pid is None else pid
    if getattr(sys, "frozen", False):
        return [sys.executable, "--restart-wait", str(pid)]
    main = Path(__file__).resolve().parent.parent / "main.py"
    return [sys.executable, str(main), "--restart-wait", str(pid)]


def spawn(cmd: list[str]) -> subprocess.Popen:
    """Chạy tách rời khỏi tiến trình hiện tại (bản cũ thoát không kéo bản mới theo)."""
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                "close_fds": True, "cwd": str(Path(cmd[1]).parent) if len(cmd) > 1 and cmd[1].endswith(".py") else None}
    if os.name == "nt":
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200))
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(cmd, **kw)


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return False
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT = còn chạy
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for_exit(pid: int, timeout: float = WAIT_SECONDS) -> bool:
    """Chờ bản cũ thoát. True = đã thoát; False = hết giờ (vẫn mở tiếp bản mới)."""
    end = time.time() + timeout
    while time.time() < end:
        if not pid_alive(pid):
            return True
        time.sleep(0.2)
    return not pid_alive(pid)


def handle_argv(argv: list[str]) -> list[str]:
    """main.py: có --restart-wait <pid> → chờ bản cũ thoát rồi bỏ 2 tham số này khỏi argv."""
    if "--restart-wait" not in argv:
        return argv
    i = argv.index("--restart-wait")
    try:
        pid = int(argv[i + 1])
    except (IndexError, ValueError):
        pid = 0
    wait_for_exit(pid)
    return argv[:i] + argv[i + 2:]
