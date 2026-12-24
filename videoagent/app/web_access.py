"""🌐 Giao diện Web — mở đúng giao diện của app trên trình duyệt (máy này + mạng nội bộ LAN / Wi-Fi).

Máy chủ HTTP thứ 2 (0.0.0.0:<cổng>, mặc định TẮT) kế thừa app/server.Handler (ảnh / video / thư viện y như cửa sổ app):
  /login, POST /web/login, /web/logout    — đăng nhập bằng mật khẩu (PBKDF2), phiên = cookie HttpOnly SameSite=Strict
  POST /rpc/<hàm>                         — gọi đúng hàm của Api (pywebview js_api) · quyền khoá màn vẫn áp dụng
  GET /events                             — sự kiện thời gian thực (Server-Sent Events) thay cho evaluate_js
  POST /web/upload?kind=&name=            — tải tệp lên thay cho hộp chọn tệp của Windows (pick_files)
  /, /index.html                          — index.html + webshim.js (thay window.pywebview) + web.css (điện thoại)
Mọi đường dẫn khác cần đăng nhập. Hàm điều khiển cửa sổ / khởi động lại / hộp thoại trên máy chủ / quản lý truy cập web
bị chặn khi gọi từ web. Mật khẩu & mã phiên chỉ lưu dạng băm; không trả về giao diện."""
import hashlib
import json
import logging
import queue
import re
import secrets
import shutil
import socket
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import audit, osutil, users, web_files
from .paths import DATA_DIR, UI_DIR
from .server import Handler

log = logging.getLogger("app.web")

STORE = DATA_DIR / "web_access"
UPLOADS = DATA_DIR / "web_uploads"
DEFAULT_PORT = 47870
COOKIE = "va_web"
SESSION_IDLE = 7 * 24 * 3600      # 7 ngày không dùng → đăng nhập lại
MAX_FAILS, LOCK_SECS = 5, 300      # sai 5 lần / 1 địa chỉ → khoá 5 phút
MAX_UPLOAD = 2 * 1024 ** 3         # 2 GB / tệp
MAX_RPC_BODY = 64 * 1024 ** 2      # 64 MB (ảnh base64 kéo thả…)
PBKDF2_ITER = 200_000
UPLOAD_KEEP_DAYS = 7

# hàm chỉ có nghĩa trên máy chạy app (cửa sổ, hộp thoại của Windows, clipboard / Claude Code của máy chủ) + quản lý web
BLOCKED = {
    "attach", "win_info", "win_minimize", "win_close", "win_toggle_maximize", "win_set_bounds", "app_restart",
    "pick_output_dir", "pick_music_dir", "tvc_pick_root", "save_srt", "open_url",
    "mcp_server_add_claude", "mcp_server_copy",
}
BLOCKED_PREFIX = ("web_access_", "ngrok_", "srvsetup_")  # truy cập web / ngrok / cài máy chủ: chỉ trong cửa sổ app (tắt nhầm = mất truy cập)
BLOCK_MSG = "Chức năng này chỉ dùng được trong cửa sổ app trên máy chủ"
OPEN_NOTE = "Mở thư mục / tệp chỉ làm được trên máy chạy app"
# lệnh khởi động chỉ dành Quản trị mà app gọi khi mở → tài khoản thường: bỏ qua êm (không báo từ chối)
QUIET_ADMIN_BOOT = {"setup_check_bg", "mcp_server_boot"}
# 🌍 /mcp: chuyển tiếp Claude Code / Codex ở máy khác (qua ngrok) → cổng MCP 127.0.0.1 của app (mã bí mật do cổng MCP kiểm)
MCP_PATH = "/mcp"
MCP_UPLOAD_MAX = 2 * 1024 ** 3 + 1024  # /mcp/up/<vé>: tệp tải lên (cổng MCP tự giới hạn 2 GB)
MCP_MAX_BODY = 16 * 1024 ** 2
MCP_MAX_FAILS, MCP_LOCK_SECS = 10, 900  # sai mã 10 lần / 1 địa chỉ → khoá 15 phút
MCP_FWD = ("authorization", "content-type", "accept", "mcp-session-id", "mcp-protocol-version", "last-event-id",
           "user-agent")
MCP_HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "date", "server"}
_HOST_RE = re.compile(r"[A-Za-z0-9.\-]+(:\d{1,5})?")


def is_mcp(path: str) -> bool:
    return path == MCP_PATH or path.startswith(MCP_PATH + "/")


def is_oauth_probe(path: str) -> bool:
    """Claude Code / Codex thiếu mã bí mật → tự dò đăng nhập OAuth (well-known, đăng ký client). App không dùng OAuth."""
    return path.startswith("/.well-known/oauth") or path.startswith("/.well-known/openid") or path in (
        "/register", "/authorize", "/token")


class WebAccessError(Exception):
    pass


# khoá API / token / mật khẩu… KHÔNG gửi ra trình duyệt: giá trị chữ bị che thành MASK. Trình duyệt gửi lại MASK (ô mật khẩu
# chưa sửa) → bỏ ô đó đi trước khi gọi hàm → giá trị cũ trên máy giữ nguyên.
# "…_key" (grok_cli_key, gemini_api_key…) là khoá; riêng "key" là MÃ ô / bước / mẫu ({"key": "topic"}) — không che,
# che nhầm làm mọi ô cấu hình trên web thành ••••••••: không hiện giá trị, không tick / lưu được
SECRET_KEY = re.compile(r"token|secret|cookie|password|passwd|api_?key|_key$|authorization|credential", re.I)
MASK = "••••••••"


def mask_secrets(data, depth: int = 0):
    if depth > 40:
        return data
    if isinstance(data, dict):
        return {k: (MASK if isinstance(v, str) and v and SECRET_KEY.search(str(k)) else mask_secrets(v, depth + 1))
                for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask_secrets(v, depth + 1) for v in data]
    return data


def strip_masked(data, depth: int = 0):
    if depth > 40:
        return data
    if isinstance(data, dict):
        return {k: strip_masked(v, depth + 1) for k, v in data.items() if v != MASK}
    if isinstance(data, list):
        return [strip_masked(v, depth + 1) for v in data]
    return data


def _now() -> float:
    return time.time()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else ""


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def pick_kinds() -> dict:
    """{kind: {"exts": [...], "multi": bool}} — lấy từ hộp chọn tệp của app (core.PICK_TYPES)."""
    from .api.core import PICK_MULTI, PICK_TYPES

    return {k: {"exts": sorted(set(e.lower() for e in re.findall(r"\*\.(\w+)", v[0]))), "multi": k in PICK_MULTI}
            for k, v in PICK_TYPES.items()}


def lan_ips() -> list[str]:
    """Địa chỉ IPv4 của máy trong mạng nội bộ (địa chỉ chính trước)."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # không gửi gói nào — chỉ để hệ điều hành chọn card mạng chính
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            ips.append(ip)
    except OSError:
        pass
    out = [ip for ip in dict.fromkeys(ips) if not ip.startswith(("127.", "169.254.", "0."))]
    return out[:4]


def qr_svg(text: str) -> str:
    """Mã QR dạng SVG (thư viện segno); thiếu thư viện → ""."""
    try:
        import io

        import segno

        buf = io.BytesIO()
        segno.make(text, error="m").save(buf, kind="svg", scale=4, border=2, dark="#0b0f0c", light="#ffffff",
                                         xmldecl=False, svgns=True, omitsize=True)
        return buf.getvalue().decode("utf-8")
    except Exception:  # noqa: BLE001
        return ""


class WebAccess:
    def __init__(self, api, settings) -> None:
        self.api, self.settings = api, settings
        self._lock = threading.RLock()
        self._httpd = None
        self._error = ""
        self._clients: list[queue.Queue] = []
        self._fails: dict[str, list] = {}
        self._mcp_fails: dict[str, list] = {}  # 🌍 /mcp sai mã bí mật theo địa chỉ: [số lần, khoá đến]
        self._ip_locks: dict[str, threading.Lock] = {}  # đăng nhập: mỗi IP 1 lượt kiểm mật khẩu 1 lúc
        self._log = deque(maxlen=200)
        self._qr: dict[str, str] = {}
        self._auth = self._load()
        self._saved_at = 0.0

    # ------------------------------------------------------------------ lưu trữ
    def _load(self) -> dict:
        data = {"sessions": {}}
        try:
            raw = json.loads((STORE / "auth.json").read_text("utf-8"))
            if isinstance(raw, dict):
                data = raw
                data.setdefault("sessions", {})
        except (OSError, ValueError):
            pass
        old = data.pop("password", None)
        if old:  # bản trước: 1 mật khẩu web chung → tài khoản "admin" (Quản trị); phiên cũ (không gắn người) bỏ
            users.store().import_admin_hash(old)
            data["sessions"] = {k: v for k, v in data["sessions"].items() if v.get("user")}
            self._auth = data
            self._save()
        return data

    def _save(self) -> None:
        STORE.mkdir(parents=True, exist_ok=True)
        tmp = STORE / "auth.json.tmp"
        tmp.write_text(json.dumps(self._auth, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(STORE / "auth.json")
        self._saved_at = _now()

    AUDIT_KIND = {"login": "web_login", "fail": "web_login_fail", "locked": "web_login_locked", "logout": "web_logout",
                  "kick": "web_logout_kick", "password": "web_password", "start": "web_access_start",
                  "stop": "web_access_stop"}

    def _event(self, kind: str, ip: str = "", detail: str = "", who: str = "") -> None:
        self._log.appendleft({"at": _iso(_now()), "kind": kind, "ip": ip, "detail": detail[:160]})
        from . import audit  # 📜 nhật ký ra tệp (bộ nhớ chỉ giữ 200 dòng cho màn Giao diện Web)

        name = who or (detail.split(" · ")[0].split(":")[0].strip() if kind in ("login", "fail", "locked") else "")
        audit.record(self.AUDIT_KIND.get(kind, f"web_{kind}"), "", {"detail": detail[:160]} if detail else None,
                     ok=kind not in ("fail", "locked"), who_name=name, via="web" if name else "", ip=ip)
        try:
            self.api._emit("web_access_changed", {"kind": kind})
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ mật khẩu & phiên
    def has_password(self) -> bool:
        """Có ít nhất 1 tài khoản Quản trị có mật khẩu (bật web mới có người vào quản lý được)."""
        return users.store().has_admin_password()

    def set_password(self, new: str) -> None:
        """Mật khẩu tài khoản 'admin' (tạo nếu chưa có) → đăng xuất 'admin' ở mọi thiết bị."""
        new = str(new or "")
        if len(new) < 6:
            raise WebAccessError("Mật khẩu web cần ít nhất 6 ký tự")
        try:
            users.store().set_admin_password(new)
        except users.UserError as exc:
            raise WebAccessError(str(exc)) from exc
        self.logout_user("admin", quiet=True)
        self._event("password", detail="Đổi mật khẩu tài khoản admin — đã đăng xuất admin ở mọi thiết bị")

    def locked_for(self, ip: str) -> int:
        rec = self._fails.get(ip)
        if rec and rec[1] > _now():
            return int(rec[1] - _now()) + 1
        return 0

    def login(self, username: str, password: str, ip: str, ua: str) -> str:
        username = str(username or "").strip().lower() or "admin"
        with self._lock:
            if len(self._ip_locks) > 1000:  # dọn khoá của IP cũ đang rảnh
                self._ip_locks = {k: v for k, v in self._ip_locks.items() if v.locked()}
            ip_lock = self._ip_locks.setdefault(ip, threading.Lock())
        # cùng IP: lần lượt từng lượt (không dò mật khẩu song song lách giới hạn sai); khác IP: kiểm song song.
        # Kiểm mật khẩu (PBKDF2 ~0,4 giây) NGOÀI khoá chung: khoá chung mọi yêu cầu / sự kiện đều chờ → trước đây mỗi lượt
        # đăng nhập làm cả máy chủ web khựng
        with ip_lock:
            return self._login_one(username, password, ip, ua)

    def _login_one(self, username: str, password: str, ip: str, ua: str) -> str:
        with self._lock:
            wait = self.locked_for(ip)
        if wait:
            raise WebAccessError(f"Sai quá nhiều lần — thử lại sau {wait // 60 + 1} phút")
        u = users.store().check(username, password)
        with self._lock:
            if u is None:
                rec = self._fails.setdefault(ip, [0, 0.0])
                rec[0] += 1
                left = MAX_FAILS - rec[0]
                if left <= 0:
                    rec[:] = [0, _now() + LOCK_SECS]
                    self._event("locked", ip, f"{username}: sai quá nhiều lần — khoá 5 phút")
                    raise WebAccessError("Sai quá nhiều lần — thử lại sau 5 phút")
                self._event("fail", ip, f"{username}: sai tên / mật khẩu hoặc tài khoản bị khoá")
                raise WebAccessError(f"Sai tên đăng nhập hoặc mật khẩu (còn {left} lần thử)")
            self._fails.pop(ip, None)
            token = secrets.token_urlsafe(32)
            self._auth["sessions"][_sha(token)] = {"user": username, "ip": ip, "ua": ua[:200], "created": _now(),
                                                    "last": _now()}
            self._prune()
            self._save()
        self._event("login", ip, f"{username} · {ua[:100]}")
        return token

    def _prune(self) -> None:
        cut = _now() - SESSION_IDLE
        self._auth["sessions"] = {k: v for k, v in self._auth["sessions"].items() if v.get("last", 0) >= cut}

    def session(self, token: str, ip: str = "") -> dict | None:
        if not token:
            return None
        key = _sha(token)
        with self._lock:
            rec = self._auth["sessions"].get(key)
            if rec is None:
                return None
            u = users.store().get(rec.get("user", ""))
            if rec.get("last", 0) < _now() - SESSION_IDLE or u is None or u.get("disabled"):
                self._auth["sessions"].pop(key, None)  # hết hạn / người dùng bị xoá, bị khoá
                self._save()
                return None
            rec["last"] = _now()
            if ip:
                rec["ip"] = ip
            if _now() - self._saved_at > 60:  # ghi "lần cuối dùng" thưa thôi
                self._save()
            return {"id": key[:12], **rec, "u": u}

    def logout_user(self, username: str, quiet: bool = False) -> int:
        """Đăng xuất 1 người dùng ở mọi thiết bị (đổi mật khẩu / khoá / xoá tài khoản)."""
        username = str(username or "").strip().lower()
        with self._lock:
            keys = [k for k, v in self._auth["sessions"].items() if v.get("user") == username]
            for k in keys:
                self._auth["sessions"].pop(k, None)
            if keys:
                self._save()
        if keys:
            self._close_streams()
            if not quiet:
                self._event("kick", detail=f"Đăng xuất {username} ({len(keys)} thiết bị)")
        return len(keys)

    def logout(self, token: str) -> None:
        with self._lock:
            rec = self._auth["sessions"].pop(_sha(token or ""), None)
            if rec is not None:
                self._save()
        if rec is not None:
            self._event("logout", rec.get("ip", ""), who=rec.get("user", ""))

    def logout_id(self, sid: str = "") -> int:
        """sid = 12 ký tự đầu mã băm phiên (giao diện chỉ thấy cái này); "" → đăng xuất mọi thiết bị."""
        with self._lock:
            keys = [k for k in self._auth["sessions"] if not sid or k.startswith(str(sid))]
            for k in keys:
                self._auth["sessions"].pop(k, None)
            if keys:
                self._save()
        if keys:
            self._close_streams()
            self._event("kick", detail=f"Đăng xuất {len(keys)} thiết bị")
        return len(keys)

    # ------------------------------------------------------------------ sự kiện thời gian thực
    def subscribe(self, user: dict | None = None) -> queue.Queue:
        q = queue.Queue(maxsize=1000)
        q.va_user = user  # 👥 chỉ nhận sự kiện của không gian người này đang xem (+ sự kiện hệ thống)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def broadcast(self, event: str, data, space: str | None = None) -> None:
        if not self._clients:
            return
        try:
            payload = json.dumps({"event": event, "data": mask_secrets(data)}, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return
        with self._lock:
            for q in list(self._clients):
                u = getattr(q, "va_user", None)
                if space is not None and u is not None and                         users.viewing(u["username"], users.perms(u)["admin"]) != space:
                    continue  # sự kiện của không gian khác
                try:
                    q.put_nowait(payload)
                except queue.Full:  # trình duyệt treo / mạng chậm → bỏ kết nối (trình duyệt tự nối lại)
                    self._clients.remove(q)
                    q.queue.clear()
                    q.put_nowait(None)

    def _close_streams(self) -> None:
        """Đăng xuất / đổi mật khẩu → đóng mọi luồng sự kiện (trình duyệt nối lại → bị hỏi đăng nhập)."""
        with self._lock:
            clients, self._clients = self._clients, []
        for q in clients:
            try:
                q.put_nowait(None)
            except queue.Full:
                pass

    # ------------------------------------------------------------------ chặn hàm
    @staticmethod
    def blocked(name: str, args: list) -> str:
        if name in BLOCKED or name.startswith(BLOCKED_PREFIX):
            return BLOCK_MSG
        return ""

    def permit(self, u: dict, name: str, args: list) -> str:
        """👥 "" = được gọi; còn lại = lý do từ chối. Quyền theo vai trò / màn; huỷ / xoá chỉ việc của mình; giới hạn
        số tác vụ cùng lúc + số lượt mỗi ngày (Quản trị không giới hạn)."""
        why = users.check_call(u, name, args)
        if why or users.perms(u)["admin"]:
            return why
        me = u["username"]
        if name in users.CANCEL:
            items = (self.api.system_progress() or {}).get("active") or []
            if users.owned_by_other(u, args, items):
                return "Bạn chỉ dừng được tác vụ của mình"
        if name in ("delete_video", "delete_images") and args:
            if self._lib_owner(name, str(args[0])) not in (None, me):
                return "Bạn chỉ xoá được video / ảnh do mình tạo"
        if name in users.SPEND:
            lim = users.limits_of(u)  # 👥 theo nhóm nếu thuộc nhóm
            if lim["daily"] and users.store().today(me) >= lim["daily"]:
                return f"Bạn đã dùng hết {lim['daily']} lượt tạo hôm nay — nhờ Quản trị tăng giới hạn"
            if lim["concurrent"]:
                act = users.filter_progress(self.api.system_progress() or {}, u).get("active") or []
                if len(act) >= lim["concurrent"]:
                    return (f"Bạn đang có {len(act)} tác vụ chạy / chờ — tối đa {lim['concurrent']} cùng lúc, "
                            f"chờ bớt rồi tạo tiếp")
        return ""

    def _lib_owner(self, name: str, job_id: str) -> str | None:
        """Người tạo video / bộ ảnh trong thư viện (None = không đọc được → để lệnh tự báo lỗi)."""
        try:
            from .config import settings

            if name == "delete_video":
                from .library import load_job

                return load_job(settings.output_dir, job_id)[1].get("owner") or ""
            from .image_library import META, job_path

            return json.loads((job_path(settings.output_dir, job_id) / META).read_text("utf-8")).get("owner") or ""
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------ máy chủ
    def port(self) -> int:
        try:
            p = int(self.settings.get("web_access_port") or DEFAULT_PORT)
        except (TypeError, ValueError):
            p = DEFAULT_PORT
        return p if 1024 <= p <= 65535 else DEFAULT_PORT

    def running(self) -> bool:
        return self._httpd is not None

    def start(self) -> None:
        with self._lock:
            if self._httpd is not None:
                return
            if not self.has_password():
                raise WebAccessError("Đặt mật khẩu web trước khi bật")
            try:
                httpd = _QuietServer(("0.0.0.0", self.port()), make_handler(self))
            except OSError as exc:
                self._error = f"Không mở được cổng {self.port()}: {exc}"
                raise WebAccessError(self._error) from exc
            httpd.daemon_threads = True
            self._httpd, self._error = httpd, ""
            threading.Thread(target=httpd.serve_forever, daemon=True, name="web-access").start()
        log.info("Giao diện Web mở ở cổng %s", self.port())
        self._event("start", detail=f"Mở cổng {self.port()}")
        threading.Thread(target=clean_uploads, daemon=True, name="web-uploads-clean").start()

    def stop(self) -> None:
        with self._lock:
            httpd, self._httpd = self._httpd, None
        if httpd is None:
            return
        self._close_streams()
        httpd.shutdown()
        httpd.server_close()
        self._event("stop", detail="Đã tắt")

    def set(self, on=None, port=None) -> None:
        if port not in (None, ""):
            try:
                p = int(port)
            except (TypeError, ValueError) as exc:
                raise WebAccessError("Cổng không hợp lệ") from exc
            if not 1024 <= p <= 65535:
                raise WebAccessError("Cổng phải trong khoảng 1024–65535")
            mcp = int(self.settings.get("mcp_server_port") or 0)
            if p == mcp:
                raise WebAccessError(f"Cổng {p} đang dùng cho MCP — chọn cổng khác")
            if p != self.port():
                self.settings.update({"web_access_port": p})
                if self.running():
                    self.stop()
                    self.start()
        if on is not None:
            on = bool(on)
            if on:
                self.start()
            else:
                self.stop()
            self.settings.update({"web_access_on": on})

    def boot(self) -> None:
        """Mở app: bật lại nếu lần trước đang bật (lỗi cổng → ghi lỗi, không chặn app)."""
        if self.settings.get("web_access_on") and not self.running():
            try:
                self.start()
            except WebAccessError:
                pass

    def urls(self) -> list[str]:
        p = self.port()
        return [f"http://{ip}:{p}/" for ip in lan_ips()] + [f"http://127.0.0.1:{p}/"]

    def state(self) -> dict:
        with self._lock:
            self._prune()
            sessions = sorted(({"id": k[:12], "user": v.get("user", ""), "ip": v.get("ip", ""), "ua": v.get("ua", ""),
                                "created": _iso(v.get("created", 0)), "last": _iso(v.get("last", 0))}
                               for k, v in self._auth["sessions"].items()), key=lambda s: s["last"], reverse=True)
            clients = len(self._clients)
        urls = self.urls()
        qr = {}
        if self.running():
            for u in urls[:-1]:
                if u not in self._qr:
                    self._qr[u] = qr_svg(u)
                qr[u] = self._qr[u]
        return {"on": bool(self.settings.get("web_access_on")), "running": self.running(), "port": self.port(),
                "error": self._error, "has_password": self.has_password(), "urls": urls, "qr": qr,
                "sessions": sessions, "clients": clients, "log": list(self._log)[:60]}

    def clear_log(self) -> None:
        self._log.clear()


class _QuietServer(ThreadingHTTPServer):
    # 🌍 qua ngrok (HTTP/2) trình duyệt tải ~60 tệp CÙNG LÚC, ngrok mở 1 kết nối/yêu cầu gần như tức thì → hàng đợi
    # mặc định 5 tràn, Windows từ chối kết nối → ngrok báo 502. Trong mạng LAN trình duyệt chỉ mở ~6 kết nối nên không gặp.
    request_queue_size = 256

    def handle_error(self, request, client_address) -> None:
        """Trình duyệt / điện thoại đóng kết nối giữa chừng (chuyển trang, khoá màn hình…) → bỏ qua, không in traceback."""
        import sys

        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        log.warning("web: lỗi xử lý yêu cầu từ %s", client_address, exc_info=True)


def clean_uploads() -> None:
    """Xoá thư mục tải lên cũ hơn 7 ngày."""
    if not UPLOADS.is_dir():
        return
    cut = _now() - UPLOAD_KEEP_DAYS * 86400
    for d in UPLOADS.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cut:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _uploaded(paths) -> list[str]:
    """Danh sách tệp trình duyệt gửi kèm lệnh: chỉ nhận tệp có thật trong thư mục tải lên của web (không tin đường dẫn
    tuỳ ý — không cho lấy tệp khác trên máy chủ)."""
    out = []
    base = UPLOADS.resolve()
    for raw in (paths if isinstance(paths, list) else [])[:50]:
        try:
            p = Path(str(raw or "")).resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if p.is_file() and p.is_relative_to(base):
            out.append(str(p))
    return out


def _safe_name(name: str) -> str:
    name = Path(str(name or "tep").replace("\\", "/")).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "tep"
    return name[-120:]


def make_handler(web: WebAccess):
    class WebHandler(Handler):
        server_version = "VideoAgentWeb"
        sys_version = ""
        HOST = False  # không gian theo người đăng nhập (không phải cửa sổ app)

        def handle_one_request(self) -> None:
            self._xh = []  # header thêm cho phản hồi kế tiếp (tải tệp: Content-Disposition…)
            users.mark_host(False)  # luồng xử lý có thể kế thừa cờ cửa sổ app từ luồng mở máy chủ → bỏ
            users.set_current(None)
            users.set_task_owner(None)
            try:
                super().handle_one_request()
            finally:
                users.set_current(None)

        # ---- tiện ích
        def end_headers(self) -> None:
            self.send_header("X-Frame-Options", "SAMEORIGIN")  # khung xem trước mẫu (cùng trang) được, trang lạ không
            for k, v in getattr(self, "_xh", []):
                self.send_header(k, v)
            self._xh = []
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            super().end_headers()

        def _via_tunnel(self) -> bool:
            """🌍 Yêu cầu đi qua ngrok (tiến trình ngrok trên CHÍNH máy này chuyển tiếp, kèm X-Forwarded-For)."""
            peer = self.client_address[0] if self.client_address else ""
            return peer in ("127.0.0.1", "::1") and bool(self.headers.get("X-Forwarded-For"))

        def _ip(self) -> str:
            """Địa chỉ người dùng: qua ngrok mọi yêu cầu đến từ 127.0.0.1 → lấy địa chỉ thật ngrok gửi kèm (nếu không,
            1 người gõ sai mật khẩu 5 lần sẽ khoá tất cả). Chỉ tin X-Forwarded-For khi đến từ chính máy này."""
            peer = self.client_address[0] if self.client_address else ""
            if self._via_tunnel():
                real = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()[:64]
                if real:
                    return f"{real} · Internet"
            return peer

        def _secure(self) -> str:
            return "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""

        def _token(self) -> str:
            try:
                c = SimpleCookie(self.headers.get("Cookie", ""))
                return c[COOKIE].value if COOKIE in c else ""
            except Exception:  # noqa: BLE001
                return ""

        def _json(self, obj, status: int = 200, cookie: str | None = None) -> None:
            body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if len(body) > 2048 and self._gzip_ok():  # ⚡ kết quả RPC lớn (danh sách, bảng Canvas…) → nén khi gửi qua mạng
                import gzip

                body = gzip.compress(body, 5)
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if cookie is not None:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)

        def _redirect(self, to: str) -> None:
            self.send_response(302)
            self.send_header("Location", to)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _same_origin(self) -> bool:
            """Chống gọi chéo trang: POST phải có X-VA (trang khác không gửi được header lạ mà không qua preflight)
            và Origin (nếu có) trùng Host."""
            if self.headers.get("X-VA") != "1":
                return False
            origin = self.headers.get("Origin")
            if not origin:
                return True
            got = urlsplit(origin).netloc.lower()
            if got == self.headers.get("Host", "").lower():
                return True
            if self._via_tunnel():
                # 🌍 ngrok có thể đổi Host thành 127.0.0.1:<cổng> → so với tên miền gốc ngrok gửi kèm
                # hoặc đúng đường dẫn công khai của đường hầm ngrok đang chạy trên máy này
                fwd = self.headers.get("X-Forwarded-Host", "").split(",")[0].strip().lower()
                if fwd and got == fwd:
                    return True
                ng = getattr(web.api, "_ngrok_obj", None)
                pub = str(getattr(ng, "url", "") or "")
                if pub and got == urlsplit(pub).netloc.lower():
                    return True
            return False

        def _drain(self, limit: int = 1024 * 1024) -> None:
            """Trả lỗi sớm → đọc bỏ phần thân nhỏ trước (Windows cắt ngang kết nối nếu còn dữ liệu chưa đọc → trình
            duyệt không nhận được thông báo lỗi). Thân lớn (tải tệp) → đóng kết nối luôn."""
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if 0 < n <= limit:
                self.rfile.read(n)
            elif n > limit:
                self.close_connection = True

        def _body(self, limit: int) -> bytes | None:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return None
            if n < 0 or n > limit:
                return None
            return self.rfile.read(n) if n else b""

        # ---- GET
        def do_GET(self) -> None:  # noqa: N802
            path = unquote(urlsplit(self.path).path)
            if is_mcp(path):
                return self._mcp_proxy("GET")
            if is_oauth_probe(path):
                return self._no_oauth()
            if path == "/login":
                return self._send_file(UI_DIR / "weblogin.html")
            if path == "/favicon.ico":
                return self.send_error(404)
            sess = web.session(self._token(), self._ip())
            if sess is None:
                if path in ("/", "/index.html"):
                    return self._redirect("/login")
                return self._json({"ok": False, "error": "Chưa đăng nhập", "login": True}, 401)
            users.set_current(sess["u"])  # ảnh / video / file / sự kiện: chỉ trong không gian của người đăng nhập
            if path in ("/", "/index.html"):
                return self._index()
            if path == "/events":
                return self._events()
            if path == "/web/kinds":
                return self._json({"ok": True, "kinds": pick_kinds()})
            if path == "/web/me":  # 👥 người đang đăng nhập + quyền (giao diện ẩn màn không được dùng)
                return self._json({"ok": True, "user": users.store().public(sess["user"])})
            if path == "/web/file":  # 📥 tải tệp về / xem ảnh, video trong hộp thư mục (chỉ không gian của mình)
                return self._web_file(parse_qs(urlsplit(self.path).query))
            if path == "/web/ls":
                return self._web_ls(parse_qs(urlsplit(self.path).query))
            return super().do_GET()

        def _index(self) -> None:
            from .server import versioned

            html = (UI_DIR / "index.html").read_text("utf-8")
            html = html.replace('<script src="app.js"></script>',
                                '<script src="webshim.js"></script>\n<script src="app.js"></script>', 1)
            html = html.replace("</head>", '<link rel="stylesheet" href="web.css">\n</head>', 1)
            html = versioned(html)  # ⚡ js / css gắn phiên bản → trình duyệt giữ lại khi F5
            self._send_bytes(html.encode("utf-8"), "text/html; charset=utf-8")

        def _web_file(self, qs: dict) -> None:
            from .config import settings

            try:
                target = web_files.check((qs.get("p") or [""])[0], settings, "file")
            except web_files.WebFileError as exc:
                return self._json({"ok": False, "error": str(exc)}, 404)
            from urllib.parse import quote

            mode = "attachment" if (qs.get("dl") or [""])[0] == "1" else "inline"
            ascii_name = target.name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
            self._xh = [("Content-Disposition", f"{mode}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(target.name)}"),
                        # HTML / SVG trong thư mục kết quả không chạy được script trên trang này
                        ("Content-Security-Policy", "sandbox")]
            self._send_file(target)

        def _web_ls(self, qs: dict) -> None:
            from .config import settings

            try:
                return self._json({"ok": True, **web_files.listing((qs.get("p") or [""])[0], settings)})
            except web_files.WebFileError as exc:
                return self._json({"ok": False, "error": str(exc)})

        def _events(self) -> None:
            q = web.subscribe(users.current())
            token = self._token()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                self.wfile.write(b"retry: 3000\n\n")
                self.wfile.flush()
                while web.running():
                    try:
                        msg = q.get(timeout=15)
                    except queue.Empty:
                        if web.session(token) is None:
                            break
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        continue
                    if msg is None:
                        break
                    self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                    self.wfile.flush()
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError):
                pass
            finally:
                web.unsubscribe(q)

        # ---- POST
        def do_POST(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            path = unquote(parts.path)
            if is_mcp(path):  # Claude Code / Codex: không có phiên web, xác thực bằng mã bí mật MCP / vé tải tệp
                return self._mcp_proxy("POST")
            if is_oauth_probe(path):  # trước đây rơi vào kiểm Origin → 403 khó hiểu ("Dynamic Client Registration rejected")
                return self._no_oauth()
            if not self._same_origin():
                self._drain()
                return self._json({"ok": False, "error": "Yêu cầu không hợp lệ"}, 403)
            if path == "/web/login":
                body = self._body(4096)
                try:
                    data = json.loads(body or b"{}")
                    name, pw = str(data.get("username") or ""), str(data.get("password") or "")
                except (ValueError, AttributeError):
                    name, pw = "", ""
                try:
                    token = web.login(name, pw, self._ip(), self.headers.get("User-Agent", ""))
                except WebAccessError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 403)
                cookie = f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_IDLE}{self._secure()}"
                return self._json({"ok": True}, cookie=cookie)
            sess = web.session(self._token(), self._ip())
            if sess is None:
                self._drain()
                return self._json({"ok": False, "error": "Chưa đăng nhập", "login": True}, 401)
            if path == "/web/logout":
                web.logout(self._token())
                return self._json({"ok": True}, cookie=f"{COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0{self._secure()}")
            if path.startswith("/rpc/"):
                return self._rpc(path[len("/rpc/"):], sess)
            if path == "/web/upload":
                return self._upload(parse_qs(parts.query))
            return self._json({"ok": False, "error": "Không có"}, 404)

        def _rpc(self, name: str, sess: dict) -> None:
            body = self._body(MAX_RPC_BODY)
            if body is None:
                return self._json({"ok": False, "error": "Dữ liệu quá lớn"}, 413)
            try:
                data = json.loads(body or b"{}")
                args = data.get("args") or []
                picked = data.get("files")  # 🌐 lần gọi lại sau khi trình duyệt đã chọn + tải tệp lên
            except (ValueError, AttributeError):
                return self._json({"ok": False, "error": "JSON lỗi"}, 400)
            if picked is not None:
                picked = _uploaded(picked)
            if not isinstance(args, list):
                return self._json({"ok": False, "error": "args phải là danh sách"}, 400)
            api = web.api
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,80}", name) or not callable(getattr(type(api), name, None)):
                return self._json({"ok": False, "error": f"Không có lệnh {name}"}, 404)
            reason = web.blocked(name, args)
            if reason:
                return self._json({"ok": True, "result": {"ok": False, "error": reason, "blocked": True}})
            u = sess["u"]
            reason = web.permit(u, name, args)  # 👥 quyền theo vai trò / màn / giới hạn lượt
            if reason and name in QUIET_ADMIN_BOOT:
                return self._json({"ok": True, "result": None})
            if reason:
                if not users.is_read(name):  # 📜 lệnh ghi bị từ chối quyền cũng vào nhật ký
                    audit.record(name, "", audit.call_detail(name, args, {}), ok=False, error=f"Bị từ chối: {reason}",
                                 who_name=u["username"], via="web", ip=self._ip())
                return self._json({"ok": True, "result": {"ok": False, "error": reason, "denied": True}})
            args = strip_masked(args)
            osutil._ctx.web, osutil._ctx.skipped, osutil._ctx.offers = True, None, []
            osutil._ctx.picked = picked
            users.set_current(u)  # tác vụ / bài đăng tạo trong lệnh này mang tên người dùng
            audit._ctx.ip = self._ip()
            try:
                result = getattr(api, name)(*args)
            except osutil.NeedPick as need:  # lệnh cần chọn tệp → trình duyệt mở hộp chọn tệp rồi gọi lại
                return self._json({"ok": True, "pick": need.kind})
            except Exception as exc:  # noqa: BLE001 — giống pywebview: lỗi Python → promise bị từ chối
                log.warning("web rpc %s lỗi: %s", name, exc, exc_info=True)
                return self._json({"ok": False, "error": str(exc) or type(exc).__name__}, 500)
            finally:
                skipped, opened = osutil._ctx.skipped, osutil._ctx.offers
                osutil._ctx.web, osutil._ctx.skipped, osutil._ctx.offers = False, None, None
                osutil._ctx.picked = None
                files, ferr = [], ""
                if opened:  # 📥 lệnh "mở" tệp / thư mục → trình duyệt tải về / mở hộp thư mục (kiểm trong không gian u)
                    from .config import settings

                    try:
                        files, ferr = web_files.offers(opened, settings)
                    except Exception as exc:  # noqa: BLE001
                        ferr = str(exc)
                users.set_current(None)
                audit._ctx.ip = ""
            if name in users.SPEND and not (isinstance(result, dict) and result.get("ok") is False):
                users.store().record(u["username"])  # 1 lượt
            if name == "system_progress":
                result = users.filter_progress(result, u)
            note = "" if files or not skipped else (ferr or OPEN_NOTE)
            return self._json({"ok": True, "result": mask_secrets(result), "note": note, "files": files})

        def _upload(self, qs: dict) -> None:
            kind = (qs.get("kind") or [""])[0]
            name = _safe_name((qs.get("name") or [""])[0])
            info = pick_kinds().get(kind)
            if info is None:
                self._drain()
                return self._json({"ok": False, "error": "Loại tệp không hợp lệ"}, 400)
            ext = Path(name).suffix.lower().lstrip(".")
            if ext not in info["exts"]:
                self._drain()
                return self._json({"ok": False, "error": f"Không nhận tệp .{ext or '?'} ở đây"}, 400)
            try:
                n = int(self.headers.get("Content-Length") or -1)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_UPLOAD:
                return self._json({"ok": False, "error": "Tệp quá lớn (tối đa 2 GB)"}, 413)
            folder = UPLOADS / datetime.now().strftime("%Y%m%d")
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{uuid.uuid4().hex[:8]}_{name}"
            left = n
            try:
                with open(target, "wb") as fh:
                    while left > 0:
                        chunk = self.rfile.read(min(1024 * 1024, left))
                        if not chunk:
                            break
                        fh.write(chunk)
                        left -= len(chunk)
            except OSError as exc:
                target.unlink(missing_ok=True)
                return self._json({"ok": False, "error": f"Không lưu được: {exc}"}, 500)
            if left:
                target.unlink(missing_ok=True)
                return self._json({"ok": False, "error": "Tải lên bị ngắt"}, 400)
            return self._json({"ok": True, "path": str(target)})

        def do_DELETE(self) -> None:  # noqa: N802 — MCP: đóng phiên
            if is_mcp(unquote(urlsplit(self.path).path)):
                return self._mcp_proxy("DELETE")
            self._drain()
            return self._json({"ok": False, "error": "Không có"}, 404)

        def do_PUT(self) -> None:  # noqa: N802 — MCP: tải tệp lên bằng link dùng 1 lần (curl -T)
            if is_mcp(unquote(urlsplit(self.path).path)):
                return self._mcp_proxy("PUT")
            self._drain()
            return self._json({"ok": False, "error": "Không có"}, 404)

        def _mcp_base(self) -> str:
            """Địa chỉ gốc Claude đã gọi (https://<ngrok> / http://<máy chủ>:<cổng>) → link tải tệp trả đúng đường này."""
            proto = self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower() if self._via_tunnel() else ""
            host = (self.headers.get("X-Forwarded-Host", "").split(",")[0].strip() if self._via_tunnel() else "") \
                or self.headers.get("Host", "").strip()
            if proto not in ("http", "https"):
                proto = "http"
            return f"{proto}://{host}" if _HOST_RE.fullmatch(host) else ""

        # ---- 🌍 /mcp → cổng MCP của app
        def _mcp_req_body(self) -> bytes | None:
            if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                out = bytearray()
                while True:
                    line = self.rfile.readline(1024)
                    try:
                        size = int(line.split(b";")[0].strip() or b"0", 16)
                    except ValueError:
                        return None
                    if size == 0:
                        while self.rfile.readline(1024) not in (b"\r\n", b"\n", b""):
                            pass
                        return bytes(out)
                    if len(out) + size > MCP_MAX_BODY:
                        return None
                    out += self.rfile.read(size)
                    self.rfile.readline(8)
            return self._body(MCP_MAX_BODY)

        def _no_oauth(self) -> None:
            from .mcp_server import NO_TOKEN_MSG

            self._drain()
            return self._json({"error": "invalid_request", "error_description": NO_TOKEN_MSG}, 404)

        def _mcp_proxy(self, method: str) -> None:
            import http.client

            mcps = getattr(web.api, "_mcp_server_obj", None)
            ip = self._ip()
            parts = urlsplit(self.path)
            path = unquote(parts.path)
            if mcps is None or not mcps.remote() or not mcps.running():
                self._drain()
                why = ("Quản trị chưa bật “Cho nối qua ngrok” ở Kết nối MCP" if mcps is None or not mcps.remote()
                       else "Cổng MCP của app đang tắt")
                return self._json({"error": why}, 404 if mcps is None or not mcps.remote() else 503)
            with web._lock:
                rec = web._mcp_fails.get(ip)
                wait = int(rec[1] - _now()) + 1 if rec and rec[1] > _now() else 0
            if wait:
                self._drain()
                self._xh = [("Retry-After", str(wait))]
                return self._json({"error": "Sai mã quá nhiều lần — tạm khoá"}, 429)
            stream_len = -1  # PUT (tải tệp lên): chuyển thẳng từng mẩu, không giữ cả tệp trong bộ nhớ
            body = b""
            if method == "PUT":
                try:
                    stream_len = int(self.headers.get("Content-Length") or -1)
                except ValueError:
                    stream_len = -1
                if stream_len < 0:
                    self.close_connection = True
                    return self._json({"error": "Thiếu Content-Length (dùng curl -T <tệp> <link>)"}, 411)
                if stream_len > MCP_UPLOAD_MAX:
                    self.close_connection = True
                    return self._json({"error": "Tệp quá lớn (tối đa 2 GB)"}, 413)
            elif method == "POST":
                body = self._mcp_req_body()
                if body is None:
                    self.close_connection = True
                    return self._json({"error": "Dữ liệu quá lớn"}, 413)
            headers = {k: self.headers[k] for k in MCP_FWD if self.headers.get(k)}
            if self._via_tunnel():
                headers["x-va-remote"] = ip.replace(" · Internet", "")
            else:
                headers["x-va-client"] = ip  # 📜 nhật ký theo dõi MCP: IP người gọi qua Giao diện Web (mạng nội bộ)
            base = self._mcp_base()
            if base:
                headers["x-va-base"] = base
            target = path + (f"?{parts.query}" if parts.query else "")
            conn = http.client.HTTPConnection("127.0.0.1", mcps.port(), timeout=600)
            try:
                if method == "PUT":
                    conn.putrequest("PUT", target, skip_accept_encoding=True)
                    for k, v in headers.items():
                        conn.putheader(k, v)
                    conn.putheader("Content-Length", str(stream_len))
                    conn.endheaders()
                    left = stream_len
                    while left > 0:
                        chunk = self.rfile.read(min(1024 * 1024, left))
                        if not chunk:
                            break
                        conn.send(chunk)
                        left -= len(chunk)
                    if left:
                        self.close_connection = True
                else:
                    conn.request(method, target, body=body or None, headers=headers)
                resp = conn.getresponse()
            except OSError as exc:
                conn.close()
                self.close_connection = True
                return self._json({"error": f"Không nối được cổng MCP của app: {exc}"}, 502)
            try:
                locked = False
                with web._lock:
                    if resp.status == 401:
                        rec = web._mcp_fails.setdefault(ip, [0, 0.0])
                        rec[0] += 1
                        if rec[0] >= MCP_MAX_FAILS:
                            rec[:] = [0, _now() + MCP_LOCK_SECS]
                            locked = True
                            log.warning("MCP qua web: %s sai mã %s lần — khoá %s giây", ip, MCP_MAX_FAILS, MCP_LOCK_SECS)
                    elif resp.status < 400 and path == MCP_PATH:
                        web._mcp_fails.pop(ip, None)
                if locked:  # 📜 nhật ký theo dõi MCP
                    try:
                        mcps.event("auth", "locked", ip=ip.replace(" · Internet", ""), ok=False,
                                   via="ngrok" if self._via_tunnel() else "web",
                                   error=f"Sai mã {MCP_MAX_FAILS} lần — khoá IP {MCP_LOCK_SECS // 60} phút")
                    except Exception:  # noqa: BLE001
                        log.exception("Ghi nhật ký MCP lỗi")
                length = resp.getheader("Content-Length")
                self.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() not in MCP_HOP:
                        self.send_header(k, v)
                if length is not None:  # biết độ dài (JSON, tệp tải về): chuyển từng mẩu 1 MB
                    self.send_header("Content-Length", length)
                    self.end_headers()
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                    return
                # luồng sự kiện (text/event-stream): chuyển tiếp từng mẩu ngay khi có, đóng kết nối là hết luồng
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                while True:
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException):
                self.close_connection = True  # Claude ngắt / hết giờ chờ → bỏ
            finally:
                conn.close()

        def do_HEAD(self) -> None:  # noqa: N802
            self.send_error(405)

    return WebHandler
