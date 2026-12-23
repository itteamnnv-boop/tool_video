"""🌍 Truy cập từ Internet (ngrok) — mở cổng Giao diện Web (app/web_access.py) ra Internet qua ngrok (bản chính thức).

- Chạy: ngrok http 127.0.0.1:<cổng web> [--url https://<tên miền cố định>] --log stdout --log-format json
  authtoken truyền qua biến môi trường NGROK_AUTHTOKEN của riêng tiến trình ngrok (không ghi vào ngrok.yml của máy).
- Đường dẫn công khai / lỗi: đọc từ nhật ký JSON ngrok in ra ("started tunnel" → url; lvl eror/crit → err).
- Authtoken lưu ở DATA_DIR/ngrok/token.txt — KHÔNG bao giờ trả về giao diện (chỉ "đã có token").
- Chỉ mở cổng Giao diện Web (cần đăng nhập tài khoản); cổng MCP / cổng nội bộ khác không mở ra ngoài.
Cài ngrok: màn Cài đặt công cụ (winget Ngrok.Ngrok)."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from . import secret_store
from .paths import DATA_DIR

log = logging.getLogger("app.ngrok")

STORE = DATA_DIR / "ngrok"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{20,200}$")
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")
HINTS = {  # mã lỗi ngrok hay gặp → lời khuyên tiếng Việt
    "ERR_NGROK_105": "Authtoken không hợp lệ — dán lại token ở dashboard ngrok (Your Authtoken)",
    "ERR_NGROK_107": "Authtoken không hợp lệ — dán lại token ở dashboard ngrok (Your Authtoken)",
    "ERR_NGROK_108": "Tài khoản ngrok đang mở 1 phiên ở nơi khác (gói miễn phí chỉ 1 phiên) — tắt ngrok ở máy / cửa sổ kia",
    "ERR_NGROK_120": "Phiên bản ngrok quá cũ — cập nhật ở màn Cài đặt công cụ",
    "ERR_NGROK_121": "Phiên bản ngrok quá cũ — cập nhật ở màn Cài đặt công cụ",
    "ERR_NGROK_313": "Tên miền này không thuộc tài khoản ngrok của bạn — kiểm tra ở dashboard ngrok → Domains",
    "ERR_NGROK_320": "Tên miền này không thuộc tài khoản ngrok của bạn — kiểm tra ở dashboard ngrok → Domains",
    "ERR_NGROK_334": "Tên miền đang được dùng ở phiên ngrok khác — tắt phiên kia rồi bật lại",
    "ERR_NGROK_4018": "Chưa có authtoken / authtoken sai — dán token ở dashboard ngrok (Your Authtoken)",
}


class NgrokError(Exception):
    pass


def _clean_domain(value: str) -> str:
    d = str(value or "").strip().lower()
    d = re.sub(r"^https?://", "", d).strip("/")
    return d


def find_binary() -> str:
    """ngrok trong PATH / nơi winget đặt lối tắt / thư mục công cụ của app."""
    exe = shutil.which("ngrok")
    if exe:
        return exe
    for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "ngrok.exe",
              DATA_DIR / "tools" / "ngrok" / "ngrok.exe"):
        if p.is_file():
            return str(p)
    return ""


class NgrokTunnel:
    def __init__(self, settings, web_port, emit=None, binary: str | None = None) -> None:
        """web_port(): cổng Giao diện Web đang mở (0 = đang tắt)."""
        self.settings, self.web_port, self.emit = settings, web_port, emit or (lambda e, d: None)
        self._binary = binary
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self.url = ""
        self.error = ""
        self._log = deque(maxlen=80)
        self._version = ""

    # ---- token (không bao giờ trả ra ngoài)
    def _token(self) -> str:
        """🔒 token.txt lưu dạng mã hoá DPAPI — tệp cũ chữ thường được chuyển ngay ở lần đọc đầu."""
        f = STORE / "token.txt"
        try:
            tok, plain = secret_store.read_text(f)
        except OSError:
            return ""
        if plain:
            try:
                secret_store.write_text(f, tok)
            except OSError:
                pass
        return tok

    def has_token(self) -> bool:
        return bool(self._token())

    def set_token(self, token: str) -> None:
        token = str(token or "").strip()
        if not TOKEN_RE.match(token):
            raise NgrokError("Authtoken không đúng dạng — chép nguyên dòng ở dashboard ngrok → Your Authtoken")
        secret_store.write_text(STORE / "token.txt", token)
        self._event("Đã lưu authtoken")

    def clear_token(self) -> None:
        self.stop()
        (STORE / "token.txt").unlink(missing_ok=True)
        self._event("Đã xoá authtoken")

    # ---- cấu hình
    def domain(self) -> str:
        return _clean_domain(self.settings.get("ngrok_domain") or "")

    def save(self, domain=None, auto=None) -> None:
        patch = {}
        if domain is not None:
            d = _clean_domain(domain)
            if d and not DOMAIN_RE.match(d):
                raise NgrokError("Tên miền không đúng dạng — VD: ten-cua-ban.ngrok-free.app")
            patch["ngrok_domain"] = d
        if auto is not None:
            patch["ngrok_auto"] = bool(auto)
        if patch:
            restart = "ngrok_domain" in patch and patch["ngrok_domain"] != self.domain() and self.running()
            self.settings.update(patch)
            self._event("Đã lưu cấu hình")
            if restart:  # đổi tên miền khi đang chạy → mở lại với tên mới
                self.stop()
                self.start()

    # ---- ngrok
    def binary(self) -> str:
        return self._binary if self._binary is not None else find_binary()

    def version(self) -> str:
        exe = self.binary()
        if not exe:
            return ""
        if not self._version:
            try:
                out = subprocess.run([exe, "version"], capture_output=True, text=True, timeout=15,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
                m = re.search(r"(\d+\.\d+\.\d+)", out or "")
                self._version = m.group(1) if m else ""
            except (OSError, subprocess.SubprocessError):
                self._version = ""
        return self._version

    def _domain_flag(self, domain: str) -> list[str]:
        """ngrok ≥ 3.16: --url; bản cũ hơn: --domain."""
        try:
            v = tuple(int(x) for x in (self.version() or "0.0.0").split("."))
        except ValueError:
            v = (0, 0, 0)
        return [f"--url=https://{domain}"] if v >= (3, 16, 0) else [f"--domain={domain}"]

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        with self._lock:
            if self.running():
                return
            exe = self.binary()
            if not exe:
                raise NgrokError("Chưa cài ngrok — cài ở màn 🧰 Cài đặt công cụ")
            token = self._token()
            if not token:
                raise NgrokError("Chưa có authtoken ngrok — dán token rồi bật lại")
            port = int(self.web_port() or 0)
            if not port:
                raise NgrokError("Giao diện Web đang tắt — bật Giao diện Web trước")
            cmd = [exe, "http", f"127.0.0.1:{port}", "--log", "stdout", "--log-format", "json"]
            if self.domain():
                cmd += self._domain_flag(self.domain())
            env = {**os.environ, "NGROK_AUTHTOKEN": token}
            self.url, self.error = "", ""
            try:
                self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                              stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                              env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                self._proc = None
                raise NgrokError(f"Không chạy được ngrok: {exc}") from exc
            proc = self._proc
        threading.Thread(target=self._reader, args=(proc,), daemon=True, name="ngrok-log").start()
        self._event(f"Đang kết nối ngrok → cổng {port}" + (f" · {self.domain()}" if self.domain() else ""))
        self.settings.update({"ngrok_on": True})

    def wait_url(self, timeout: float = 20) -> str:
        end = time.time() + timeout
        while time.time() < end:
            if self.url or self.error or not self.running():
                break
            time.sleep(0.1)
        return self.url

    def _reader(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:  # type: ignore[union-attr]
            line = line.strip()
            if not line:
                continue
            try:
                j = json.loads(line)
            except ValueError:
                self._note_error(line)
                continue
            if j.get("msg") == "started tunnel" and str(j.get("url") or "").startswith("https://"):
                with self._lock:
                    self.url, self.error = str(j["url"]), ""
                self._event(f"Đã mở: {self.url}")
            elif j.get("lvl") in ("eror", "crit"):
                err = str(j.get("err") or j.get("msg") or "")
                if err and err != "<nil>":
                    self._note_error(err)
        rc = proc.wait()
        stopped = getattr(proc, "_va_stopped", False)
        with self._lock:
            if self._proc is proc:
                self._proc = None
                self.url = ""
                if rc not in (0, None) and not self.error and not stopped:
                    self.error = f"ngrok dừng (mã {rc})"
        if not stopped:
            self._event("ngrok đã dừng" + (f": {self.error}" if self.error else ""))

    def _note_error(self, text: str) -> None:
        text = text.strip()[:400]
        code = re.search(r"ERR_NGROK_\d+", text)
        hint = HINTS.get(code.group(0)) if code else ""
        msg = f"{hint} ({code.group(0)})" if hint else text
        with self._lock:
            self.error = msg
        self._event("Lỗi: " + msg)

    def stop(self, user: bool = True) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
            self.url = ""
        if proc is not None and proc.poll() is None:
            proc._va_stopped = True  # type: ignore[attr-defined]
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
            self._event("Đã tắt ngrok")
        if user:
            self.settings.update({"ngrok_on": False})

    def boot(self) -> None:
        """Mở app: chỉ tự bật khi đã chọn "tự mở khi mở app" và đủ điều kiện (lỗi → ghi lại, không chặn app)."""
        if self.running() or not self.settings.get("ngrok_auto"):
            return
        try:
            self.start()
        except NgrokError as exc:
            self.error = str(exc)

    # ---- trạng thái
    def _event(self, text: str) -> None:
        self._log.appendleft({"at": time.strftime("%H:%M:%S"), "text": text[:300]})
        try:
            self.emit("ngrok_changed", {})
        except Exception:  # noqa: BLE001
            pass

    def state(self) -> dict:
        exe = self.binary()
        qr = ""
        if self.url:
            from .web_access import qr_svg  # mã QR mở bằng điện thoại (cùng thư viện segno của Giao diện Web)

            qr = qr_svg(self.url)
        return {"installed": bool(exe), "version": self.version() if exe else "", "has_token": self.has_token(),
                "domain": self.domain(), "auto": bool(self.settings.get("ngrok_auto")), "running": self.running(),
                "url": self.url, "qr": qr, "error": self.error, "web_port": int(self.web_port() or 0),
                "log": list(self._log)[:40]}
