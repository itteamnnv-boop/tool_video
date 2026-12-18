"""🖥 Chế độ Máy chủ: app chạy trên 1 máy chủ Windows, người dùng (kể cả Quản trị) chỉ làm việc qua Giao diện Web.

- Claude riêng của app: CLAUDE_CONFIG_DIR = <DATA_DIR>/claude → Claude CLI không nạp extension Claude in Chrome / plugin /
  MCP của tài khoản Windows (lỗi "Browser 1" điều khiển Chrome cá nhân). Skill + lịch sử phiên dùng chung qua junction
  về ~/.claude/skills, ~/.claude/projects (không chép). Đăng nhập Claude lại 1 lần cho thư mục này.
- Tình trạng máy chủ (Quản trị xem trên Web): phiên bản, địa chỉ Web, ổ đĩa, hàng đợi, Chrome đang mở, Claude CLI,
  đăng nhập của từng profile model (kiểm tra định kỳ bằng Chrome của profile — chỉ mở trang, không gửi prompt, không tốn lượt).
- Tự chạy khi đăng nhập Windows (thư mục Startup, không cần quyền admin) + watchdog mở lại khi app thoát bất thường;
  stop.flag = Quản trị tắt có chủ ý, hold.flag = đang cập nhật / khởi động lại (watchdog chờ).
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .paths import DATA_DIR
from .util import read_json, write_json

log = logging.getLogger(__name__)

SRV_DIR = DATA_DIR / "server"
CLAUDE_HOME = DATA_DIR / "claude"
STATUS_FILE = SRV_DIR / "status.json"
STOP_FLAG = SRV_DIR / "stop.flag"
HOLD_FLAG = SRV_DIR / "hold.flag"
WATCHDOG = SRV_DIR / "watchdog.ps1"
STARTUP_NAME = "VideoAgent-MayChu.cmd"
RDP_BAT = "THOAT_RDP_GIU_PHIEN.bat"
SHARED = ("skills", "projects")  # thư mục dùng chung với ~/.claude (junction)
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOGIN_BTN = re.compile(r"^\s*(log ?in|sign ?in|đăng nhập)\s*$", re.I)


class ServerError(Exception):
    pass


def enabled(settings) -> bool:
    return bool(settings.get("server_mode", True))


# ------------------------------------------------------------------ Claude riêng của app
def user_claude() -> Path:
    return Path.home() / ".claude"


def claude_dir() -> Path:
    """Thư mục cấu hình Claude CLI app đang dùng (sau setup_claude_home = <DATA_DIR>/claude)."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or user_claude())


def claude_logged_in() -> bool:
    return (claude_dir() / ".credentials.json").is_file()


def setup_claude_home() -> Path:
    """Gọi 1 lần khi app mở: mọi tiến trình Claude con (Trợ lý TVC, chat chữ, đăng nhập) kế thừa biến môi trường này."""
    CLAUDE_HOME.mkdir(parents=True, exist_ok=True)
    os.environ["CLAUDE_CONFIG_DIR"] = str(CLAUDE_HOME)
    for name in SHARED:
        _link(user_claude() / name, CLAUDE_HOME / name)
    return CLAUDE_HOME


def _link(src: Path, dst: Path) -> None:
    if dst.exists() or dst.is_symlink():
        return
    try:
        src.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":  # junction: không cần quyền admin / Developer Mode như symlink
            subprocess.run(["cmd", "/c", "mklink", "/J", str(dst), str(src)], capture_output=True, timeout=15,
                           creationflags=NOWIN, check=True)
        else:
            os.symlink(src, dst, target_is_directory=True)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Không nối %s → %s: %s", dst, src, exc)


# ------------------------------------------------------------------ kiểm tra đăng nhập profile
_lock = threading.RLock()
_running = threading.Lock()  # mỗi lúc 1 lượt kiểm tra (mỗi lượt mở Chrome)
_thread: threading.Thread | None = None


def checks() -> dict:
    with _lock:
        try:
            data = read_json(STATUS_FILE)
        except (OSError, ValueError):  # chưa có / hỏng → coi như chưa kiểm tra
            data = {}
    return data if isinstance(data, dict) else {}


def _record(pid: str, site: str, state: str, note: str = "") -> str:
    """Ghi kết quả → trả trạng thái trước đó ("" = chưa có)."""
    with _lock:
        data = checks()
        prev = ((data.get(pid) or {}).get(site) or {}).get("state", "")
        data.setdefault(pid, {})[site] = {"state": state, "at": int(time.time()), "note": note[:200]}
        SRV_DIR.mkdir(parents=True, exist_ok=True)
        write_json(STATUS_FILE, data)
    return prev


def _check_site(pid: str, site_key: str, channel: str) -> tuple[str, str]:
    """Mở trang chat của site bằng Chrome của profile (không gửi gì) → ("ok" | "login" | "unknown", ghi chú)."""
    from playwright.sync_api import Error as PWError
    from playwright.sync_api import sync_playwright

    from .browser_profiles import profile_session, task_context
    from .llm.browser_chat import SITES, _launch

    site = SITES[site_key]
    with task_context(profile=pid), profile_session(site_key, "Kiểm tra đăng nhập") as prof, sync_playwright() as pw:
        ctx = _launch(pw, channel, visible=False, offscreen=not site.headless_ok, profile=prof)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(site.url, wait_until="domcontentloaded", timeout=60_000)
            try:
                page.wait_for_load_state("networkidle", timeout=15_000)
            except PWError:
                pass
            deadline = time.time() + 20
            while time.time() < deadline:
                if any(m in page.url for m in site.login_markers):
                    return "login", "trang chuyển tới đăng nhập"
                try:
                    body = page.inner_text("body", timeout=3_000)
                except PWError:
                    body = ""
                if any(m in body for m in site.login_markers):
                    return "login", "trang báo cần đăng nhập"
                for role in ("button", "link"):
                    try:
                        if page.get_by_role(role, name=LOGIN_BTN).first.is_visible(timeout=500):
                            return "login", "có nút Đăng nhập"
                    except PWError:
                        pass
                for sel in site.input_selectors:
                    try:
                        if page.locator(sel).first.is_visible(timeout=500):
                            return "ok", ""
                    except PWError:
                        pass
                page.wait_for_timeout(1_000)
            return "unknown", "không thấy ô chat (trang đòi xác minh / giao diện đổi?) — xem bằng 🖥 Chrome máy chủ"
        finally:
            ctx.close()


def check_profiles(only: str = "", emit=None) -> dict:
    """Kiểm tra mọi profile rảnh (hoặc chỉ profile `only`). Profile đang bận → bỏ qua lượt này. emit(event, data)."""
    from .browser_profiles import busy_ids, list_profiles
    from .llm.browser_chat import SITES

    if not _running.acquire(blocking=False):
        return {"ok": False, "error": "Đang kiểm tra — chờ lượt trước xong"}
    try:
        done = 0
        for p in list_profiles():
            if only and p["id"] != only:
                continue
            for site in [s for s in p.get("sites") or [] if s in SITES]:
                if p["id"] in busy_ids():
                    _record(p["id"], site, "busy", f"đang chạy: {busy_ids().get(p['id'], '')}")
                    continue
                try:
                    state, note = _check_site(p["id"], site, p.get("channel") or "")
                except Exception as exc:  # noqa: BLE001 — Chrome lỗi / profile đang bị giữ…
                    state, note = "error", str(exc)[:200]
                prev = _record(p["id"], site, state, note)
                done += 1
                if emit and state == "login" and prev != "login":
                    emit("srv_alert", {"text": f"⚠️ Profile “{p['name']}” chưa đăng nhập {site} — Quản trị đăng nhập lại "
                                               "(Cài đặt → Trình duyệt → Profile → 🔑 Đăng nhập)."})
        if emit:
            emit("srv_status", {"checked": done})
        return {"ok": True, "checked": done}
    finally:
        _running.release()


def start_checker(settings, emit) -> None:
    """Kiểm tra định kỳ (phút = srv_check_min, 0 = tắt), lượt đầu sau 3 phút khi app mở."""
    global _thread
    if _thread is not None:
        return

    def loop():
        time.sleep(180)
        while True:
            try:
                every = int(settings.get("srv_check_min") or 0)
            except (TypeError, ValueError):
                every = 0
            if every > 0 and enabled(settings):
                try:
                    check_profiles(emit=emit)
                except Exception:  # noqa: BLE001
                    log.exception("Kiểm tra profile định kỳ lỗi")
                time.sleep(max(15, every) * 60)
            else:
                time.sleep(300)

    _thread = threading.Thread(target=loop, name="srv-checker", daemon=True)
    _thread.start()


# ------------------------------------------------------------------ tình trạng
def disks(paths) -> list[dict]:
    out, seen = [], set()
    for raw in paths:
        if not raw:
            continue
        p = Path(str(raw)).expanduser()
        while not p.exists() and p.parent != p:
            p = p.parent
        anchor = p.anchor or str(p)
        if anchor in seen or not p.exists():
            continue
        seen.add(anchor)
        try:
            u = shutil.disk_usage(p)
        except OSError:
            continue
        out.append({"drive": anchor, "free_gb": round(u.free / 1024 ** 3, 1), "total_gb": round(u.total / 1024 ** 3, 1),
                    "low": u.free < 20 * 1024 ** 3})
    return out


def profiles_status() -> list[dict]:
    from .browser_profiles import SITE_NAMES, list_profiles

    res = checks()
    return [{"id": p["id"], "name": p["name"], "busy": p.get("busy", ""),
             "sites": [{"site": s, "label": SITE_NAMES.get(s, s), **((res.get(p["id"]) or {}).get(s) or {"state": ""})}
                       for s in p.get("sites") or []]} for p in list_profiles()]


# ------------------------------------------------------------------ tự chạy + watchdog (Windows)
WATCHDOG_PS1 = """# VideoAgent - giu app may chu luon chay (mo tu thu muc Startup khi dang nhap Windows)
$exe = '{exe}'
$srv = '{srv}'
$name = [IO.Path]::GetFileNameWithoutExtension($exe)
Remove-Item -LiteralPath (Join-Path $srv 'stop.flag') -ErrorAction SilentlyContinue
while ($true) {{
  if (-not (Get-Process -Name $name -ErrorAction SilentlyContinue)) {{
    if (Test-Path -LiteralPath (Join-Path $srv 'stop.flag')) {{ break }}
    $hold = Join-Path $srv 'hold.flag'
    if ((Test-Path -LiteralPath $hold) -and (((Get-Date) - (Get-Item -LiteralPath $hold).LastWriteTime).TotalMinutes -lt 10)) {{
      Start-Sleep -Seconds 15; continue
    }}
    Start-Process -FilePath $exe -ArgumentList '--server'
    Start-Sleep -Seconds 90
  }}
  Start-Sleep -Seconds 20
}}
"""

RDP_BAT_TEXT = """@echo off
rem VideoAgent: thoat Remote Desktop ma VAN GIU phien Windows chay (Chrome cua app van ve trang).
rem Chuot phai -> Run as administrator. Dung file nay THAY cho nut ngat ket noi Remote Desktop.
for /f "tokens=3" %%s in ('query session %USERNAME% ^| findstr /i "rdp-tcp"') do %windir%\\System32\\tscon.exe %%s /dest:console
if errorlevel 1 echo Khong chuyen duoc phien - hay chay bang quyen Administrator & pause
"""


def startup_dir() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def desktop_dir() -> Path:
    for p in (Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop", Path.home() / "OneDrive" / "Desktop"):
        if p.is_dir():
            return p
    return SRV_DIR


def app_exe() -> str:
    return sys.executable if getattr(sys, "frozen", False) else ""


def autostart_on() -> bool:
    return (startup_dir() / STARTUP_NAME).is_file()


def set_autostart(on: bool) -> None:
    link = startup_dir() / STARTUP_NAME
    if not on:
        link.unlink(missing_ok=True)
        return
    if sys.platform != "win32":
        raise ServerError("Tự chạy chỉ làm trên Windows")
    exe = app_exe()
    if not exe:
        raise ServerError("Chỉ bật được trên bản cài (VideoAgent.exe), không phải khi chạy mã nguồn")
    SRV_DIR.mkdir(parents=True, exist_ok=True)
    q = lambda s: str(s).replace("'", "''")  # noqa: E731 — chuỗi PowerShell nháy đơn
    WATCHDOG.write_text(WATCHDOG_PS1.format(exe=q(exe), srv=q(SRV_DIR)), encoding="utf-8-sig")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.write_text(f'@echo off\r\nstart "" /min powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden '
                    f'-File "{WATCHDOG}"\r\n', encoding="utf-8")


def mark(flag: Path) -> None:
    try:
        SRV_DIR.mkdir(parents=True, exist_ok=True)
        flag.write_text(str(int(time.time())), encoding="utf-8")
    except OSError:
        pass


def on_boot() -> None:
    """App mở: bỏ cờ tắt / chờ của lần trước."""
    STOP_FLAG.unlink(missing_ok=True)
    HOLD_FLAG.unlink(missing_ok=True)


def power_never_sleep() -> list[str]:
    """Không ngủ / ngủ đông khi cắm điện (màn hình tắt vẫn được — phiên Windows vẫn chạy)."""
    out = []
    for arg in ("standby-timeout-ac", "hibernate-timeout-ac"):
        try:
            p = subprocess.run(["powercfg", "/change", arg, "0"], capture_output=True, text=True, timeout=20,
                               creationflags=NOWIN)
            out.append(f"{arg}: {'OK' if p.returncode == 0 else (p.stderr or p.stdout).strip()[:120]}")
        except (OSError, subprocess.SubprocessError) as exc:
            out.append(f"{arg}: {exc}")
    return out


def write_rdp_bat() -> Path:
    path = desktop_dir() / RDP_BAT
    path.write_text(RDP_BAT_TEXT.replace("\n", "\r\n"), encoding="ascii")
    return path
