"""🖥 Màn hình từ xa — xem & điều khiển Chrome của MÁY CHỦ ngay trên Giao diện Web (chỉ Quản trị).

Dùng khi app chạy trên máy chủ, người dùng chỉ có trình duyệt:
  • cửa sổ đăng nhập model (ChatGPT, Grok, Gemini, Claude) — bấm / gõ / dán / tick xác minh từ xa
  • Chrome đang chạy tác vụ bị trang đòi xác minh (Cloudflare…) — mở xem và xử lý

Cách làm: Chrome của profile mở thêm cổng gỡ lỗi NỘI BỘ (127.0.0.1, ghi ở <profile>/DevToolsActivePort). Mỗi màn hình từ xa
= 1 luồng riêng nối vào cổng đó (Playwright connect_over_cdp — không đụng kết nối của tác vụ), bật Page.startScreencast
(JPEG) và chuyển chuột / phím qua Input.dispatch*. Ngắt màn hình từ xa KHÔNG đóng Chrome (trừ khi bấm "Xong" ở cửa sổ đăng
nhập: đóng tab để lưu phiên như khi đóng cửa sổ). Không có cookie / mật khẩu nào rời máy chủ — chỉ ảnh màn hình.
"""
from __future__ import annotations

import base64
import logging
import queue
import socket
import threading
import time
import uuid
from pathlib import Path

log = logging.getLogger("app.remote_view")

IDLE_S = 90          # trình duyệt không lấy khung hình ngần này giây → tự ngắt
MAX_S = 30 * 60      # 1 phiên xem tối đa 30 phút
FRAME_W = 1280       # ảnh gửi đi tối đa (px)
QUALITY = 60
SPECIAL_KEYS = {  # key (KeyboardEvent.key) → (code, windowsVirtualKeyCode)
    "Enter": ("Enter", 13), "Backspace": ("Backspace", 8), "Tab": ("Tab", 9), "Escape": ("Escape", 27),
    "Delete": ("Delete", 46), "ArrowLeft": ("ArrowLeft", 37), "ArrowUp": ("ArrowUp", 38),
    "ArrowRight": ("ArrowRight", 39), "ArrowDown": ("ArrowDown", 40), "Home": ("Home", 36), "End": ("End", 35),
    "PageUp": ("PageUp", 33), "PageDown": ("PageDown", 34),
}
CTRL_CMDS = {"a": "selectAll", "c": "copy", "x": "cut", "z": "undo", "y": "redo"}
MOD_BITS = {"alt": 1, "ctrl": 2, "meta": 4, "shift": 8}


class RemoteViewError(Exception):
    pass


def port_of(folder) -> int:
    """Cổng gỡ lỗi nội bộ của Chrome đang mở profile này (0 = không có / Chrome đã tắt)."""
    try:
        port = int((Path(folder) / "DevToolsActivePort").read_text("utf-8").splitlines()[0])
    except (OSError, ValueError, IndexError):
        return 0
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return port
    except OSError:
        return 0


def _pid(page) -> str:
    return str(id(page))


class Viewer:
    def __init__(self, title: str, owner: str, kind: str = "live", folder: str = "") -> None:
        self.id = uuid.uuid4().hex[:12]
        self.title, self.owner, self.kind, self.folder = title, owner, kind, folder
        self.frame = b""
        self.seq = 0
        self.size = (0, 0)  # (rộng, cao) CSS px của trang đang xem
        self.url = ""
        self.tabs: list[dict] = []
        self.error = ""
        self.status = "starting"  # starting | live | closed
        self.started = self.polled = time.time()
        self.inputs: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.close_page = False  # "Xong" ở cửa sổ đăng nhập → đóng tab (lưu phiên như đóng cửa sổ)
        self._seen: set[str] = set()
        self._lock = threading.Lock()

    # -------------------------------------------------- phía Web
    def snapshot(self, since: int = 0) -> dict:
        self.polled = time.time()
        with self._lock:
            out = {"id": self.id, "title": self.title, "kind": self.kind, "status": self.status, "seq": self.seq,
                   "w": self.size[0], "h": self.size[1], "url": self.url, "tabs": list(self.tabs), "error": self.error}
            if self.frame and self.seq != int(since or 0):
                out["jpeg"] = base64.b64encode(self.frame).decode("ascii")
        return out

    def push(self, events: list) -> None:
        self.polled = time.time()
        for ev in (events if isinstance(events, list) else [])[:200]:
            if isinstance(ev, dict):
                self.inputs.put(ev)

    def fail(self, msg: str) -> None:
        """Lỗi trước khi nối được Chrome (VD profile đang bận) → Web thấy lỗi, đóng hộp."""
        with self._lock:
            self.error, self.status = str(msg)[:300], "closed"
        self.stop_event.set()
        if not self.folder:
            _drop_later(self.id)

    def close(self, done: bool = False) -> None:
        self.close_page = bool(done) and self.kind == "login"
        self.stop_event.set()
        if not self.folder and self.status != "closed":  # chưa nối Chrome (đăng nhập chưa mở) → đóng luôn
            with self._lock:
                self.status = "closed"
            _drop_later(self.id)

    # -------------------------------------------------- luồng xem (Playwright riêng)
    def run(self, wait_s: float = 60.0) -> None:
        try:
            self._run(Path(self.folder), wait_s)
        except Exception as exc:  # noqa: BLE001
            log.info("Màn hình từ xa %s dừng: %s", self.id, exc)
            with self._lock:
                self.error = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
        finally:
            with self._lock:
                self.status = "closed"
            _drop_later(self.id)

    def _run(self, folder: Path, wait_s: float) -> None:
        from playwright.sync_api import sync_playwright

        end = time.time() + wait_s
        port = 0
        while not port and time.time() < end and not self.stop_event.is_set():
            port = port_of(folder)
            if not port:
                time.sleep(0.5)
        if self.stop_event.is_set():
            return
        if not port:
            raise RemoteViewError("Chrome của profile chưa mở (hoặc đang chạy kiểu không cho xem từ xa)")
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=20_000)
            try:
                self._loop(browser)
            finally:
                try:
                    browser.close()  # connect_over_cdp: chỉ ngắt kết nối — Chrome vẫn chạy
                except Exception:  # noqa: BLE001
                    pass

    @staticmethod
    def _pages(browser) -> list:
        return [p for ctx in browser.contexts for p in ctx.pages if not p.is_closed()]

    def _pick(self, browser, want: str = ""):
        pages = self._pages(browser)
        if want:
            hit = next((p for p in pages if _pid(p) == want), None)
            if hit is not None:
                return hit
        real = [p for p in pages if not p.url.startswith(("about:blank", "chrome://", "devtools://"))]
        return (real or pages or [None])[-1]

    def _loop(self, browser) -> None:
        page, cdp, want = None, None, ""
        last_tabs = 0.0
        while not self.stop_event.is_set():
            now = time.time()
            if now - self.polled > IDLE_S or now - self.started > MAX_S:
                break
            if page is None or page.is_closed():
                page = self._pick(browser, want)
                if page is None:
                    if self.kind == "login" and self.seq:
                        break  # đã đóng hết tab đăng nhập
                    time.sleep(0.3)
                    continue
                cdp = self._attach(page)
            if now - last_tabs > 1.0:
                last_tabs = now
                pages = self._pages(browser)
                fresh = [p for p in pages if _pid(p) not in self._seen
                         and not p.url.startswith(("about:blank", "chrome://", "devtools://"))]
                if fresh and not want:  # tab mới bật lên (VD đăng nhập Google) → xem tab đó
                    page, cdp = fresh[-1], self._attach(fresh[-1])
                tabs = []
                for p in pages[:12]:
                    try:
                        title = p.title()
                    except Exception:  # noqa: BLE001
                        title = ""
                    tabs.append({"id": _pid(p), "title": title[:80], "url": p.url[:200], "active": p == page})
                with self._lock:
                    self.url, self.tabs = page.url, tabs
            switch = self._drain(page, cdp)
            if switch:
                want, page = switch, None
                continue
            try:
                page.wait_for_timeout(60)  # cho Playwright nhận khung hình (sự kiện CDP)
            except Exception:  # noqa: BLE001 — tab vừa đóng
                page = None
        if self.close_page:
            for p in self._pages(browser):
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass

    def _attach(self, page):
        self._seen.add(_pid(page))
        cdp = page.context.new_cdp_session(page)

        def on_frame(ev):
            meta = ev.get("metadata") or {}
            with self._lock:
                self.frame = base64.b64decode(ev.get("data") or "")
                self.seq += 1
                self.size = (int(meta.get("deviceWidth") or 0), int(meta.get("deviceHeight") or 0))
                self.status = "live"
            try:
                cdp.send("Page.screencastFrameAck", {"sessionId": ev.get("sessionId")})
            except Exception:  # noqa: BLE001
                pass

        cdp.on("Page.screencastFrame", on_frame)
        try:
            page.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        cdp.send("Page.startScreencast", {"format": "jpeg", "quality": QUALITY, "maxWidth": FRAME_W,
                                          "maxHeight": FRAME_W, "everyNthFrame": 1})
        return cdp

    def _drain(self, page, cdp) -> str:
        """Chuyển các thao tác từ Web vào trang. Trả id tab cần chuyển sang ("" = không)."""
        w, h = self.size
        while True:
            try:
                ev = self.inputs.get_nowait()
            except queue.Empty:
                return ""
            t = ev.get("t")
            mods = sum(b for k, b in MOD_BITS.items() if ev.get(k))
            try:
                if t in ("down", "up", "move") and w and h:
                    cdp.send("Input.dispatchMouseEvent", {
                        "type": {"down": "mousePressed", "up": "mouseReleased", "move": "mouseMoved"}[t],
                        "x": float(ev.get("x", 0)) * w, "y": float(ev.get("y", 0)) * h, "modifiers": mods,
                        "button": "none" if t == "move" else "left", "buttons": 1 if t == "down" else 0,
                        "clickCount": 0 if t == "move" else int(ev.get("n") or 1)})
                elif t == "wheel" and w and h:
                    cdp.send("Input.dispatchMouseEvent", {
                        "type": "mouseWheel", "x": float(ev.get("x", 0)) * w, "y": float(ev.get("y", 0)) * h,
                        "deltaX": float(ev.get("dx", 0)), "deltaY": float(ev.get("dy", 0)), "modifiers": mods})
                elif t == "text":
                    text = str(ev.get("text") or "")[:5000]
                    if text:
                        cdp.send("Input.insertText", {"text": text})
                elif t == "key":
                    self._key(cdp, str(ev.get("key") or ""), mods)
                elif t == "nav":
                    if ev.get("what") == "reload":
                        page.reload(wait_until="domcontentloaded")
                    elif ev.get("what") == "back":
                        page.go_back(wait_until="domcontentloaded")
                elif t == "tab":
                    return str(ev.get("id") or "")
            except Exception as exc:  # noqa: BLE001 — 1 thao tác lỗi không làm dừng màn hình
                log.debug("remote input lỗi: %s", exc)

    @staticmethod
    def _key(cdp, key: str, mods: int) -> None:
        if key in SPECIAL_KEYS:
            code, vk = SPECIAL_KEYS[key]
            base = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk, "modifiers": mods}
            down = {**base, "type": "keyDown", "text": "\r"} if key == "Enter" else {**base, "type": "rawKeyDown"}
            cdp.send("Input.dispatchKeyEvent", down)
            cdp.send("Input.dispatchKeyEvent", {**base, "type": "keyUp"})
        elif len(key) == 1 and mods & 2:  # Ctrl+A / C / X / Z (Ctrl+V: Web gửi chữ đã dán bằng "text")
            vk = ord(key.upper())
            base = {"key": key, "code": f"Key{key.upper()}", "windowsVirtualKeyCode": vk, "modifiers": mods}
            cmd = CTRL_CMDS.get(key.lower())
            cdp.send("Input.dispatchKeyEvent", {**base, "type": "rawKeyDown", **({"commands": [cmd]} if cmd else {})})
            cdp.send("Input.dispatchKeyEvent", {**base, "type": "keyUp"})
        elif len(key) == 1:
            cdp.send("Input.insertText", {"text": key})


# ------------------------------------------------------------------ sổ màn hình đang mở
_views: dict[str, Viewer] = {}
_vlock = threading.Lock()


def _drop_later(vid: str) -> None:
    def drop():
        time.sleep(30)  # Web còn kịp đọc trạng thái "closed" / lỗi
        with _vlock:
            _views.pop(vid, None)

    threading.Thread(target=drop, daemon=True).start()


def open_view(folder, title: str, owner: str, kind: str = "live", wait_s: float = 60.0) -> Viewer:
    folder = str(Path(folder))
    v = Viewer(title, owner, kind, folder)
    with _vlock:
        for old in _views.values():
            if old.status != "closed" and old.folder.lower() == folder.lower():
                old.close()  # 1 profile chỉ 1 màn hình xem
        _views[v.id] = v
    threading.Thread(target=v.run, args=(wait_s,), daemon=True, name=f"rview-{v.id}").start()
    return v


def pending(title: str, owner: str, kind: str = "login") -> Viewer:
    """Màn hình chờ Chrome mở (cửa sổ đăng nhập: profile chọn lúc mở) → start(v, folder) khi biết thư mục."""
    v = Viewer(title, owner, kind)
    with _vlock:
        _views[v.id] = v
    return v


def start(v: Viewer, folder, wait_s: float = 60.0) -> None:
    v.folder = str(Path(folder))
    threading.Thread(target=v.run, args=(wait_s,), daemon=True, name=f"rview-{v.id}").start()


def get(vid: str) -> Viewer:
    with _vlock:
        v = _views.get(str(vid or ""))
    if v is None:
        raise RemoteViewError("Màn hình từ xa đã đóng")
    return v


def running_chromes() -> list[dict]:
    """Chrome của các profile đang mở trên máy chủ (có cổng nội bộ để xem)."""
    from . import browser_profiles

    out = []
    for p in browser_profiles.list_profiles():
        if port_of(browser_profiles.profile_dir(p["id"])):
            out.append({"id": p["id"], "name": p.get("name") or p["id"], "busy": p.get("busy") or "",
                        "sites": p.get("sites") or []})
    return out
