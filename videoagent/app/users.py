"""👥 Người dùng & phân quyền cho Giao diện Web (app/web_access.py) — dữ liệu dùng chung (A1), ghi tên người tạo.

- Tài khoản: tên đăng nhập + mật khẩu (PBKDF2), vai trò (Quản trị / Biên tập / Duyệt & đăng / Xem), màn được dùng
  (mặc định theo vai trò, sửa được), giới hạn (số tác vụ chạy cùng lúc, số lượt mỗi ngày), khoá tài khoản.
- Cửa sổ app trên máy chủ = Chủ (toàn quyền, không giới hạn). Người dùng hiện tại theo LUỒNG: web đặt khi xử lý 1 lệnh
  (set_current), luồng tác vụ đặt chủ tác vụ (set_task_owner) → video / ảnh / bài đăng tạo ra mang tên người tạo.
- check_call(): quyền từng lệnh API — đọc: ai đăng nhập cũng được; ghi: cần màn tương ứng; tốn lượt: cần quyền tạo;
  đăng bài / quảng cáo: cần quyền đăng; cấu hình app (Cài đặt, tài khoản AI, công cụ, MCP, người dùng): chỉ Quản trị.
Lưu ở DATA_DIR/users/users.json (mật khẩu chỉ lưu mã băm) + usage.json (số lượt theo ngày)."""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from datetime import datetime, timedelta

from .paths import DATA_DIR

STORE = DATA_DIR / "users"
PBKDF2_ITER = 200_000
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
OWNER_LABEL = "Máy chủ"  # tác vụ tạo từ cửa sổ app (chủ máy)

# màn giao cho người dùng được (data-view ở thanh bên / thanh trên; chiến dịch & workflow gộp nhiều mục)
SCREENS = {
    "create": "Tạo video", "images": "Tạo hình ảnh", "library": "Thư viện video", "imglib": "Thư viện hình ảnh",
    "studio": "Studio", "mstudio": "Studio Muse AI", "canvas": "Canvas", "fcanvas": "Grok Canvas", "tvc": "Trợ lý TVC",
    "channel": "Trợ lý nuôi kênh", "cast": "Nhân vật & Layout", "content": "Viết content", "seedance": "Seedance",
    "campaign": "Chiến dịch", "workflow": "Workflow", "posts": "Quản lý bài đăng", "ads": "Quảng cáo Facebook",
    "adbot": "Trợ lý quảng cáo",
}
ADMIN_VIEWS = ("settings", "setup", "mcp", "users")  # chỉ Quản trị
VIEW_OF = {"campaign": ("camp-new", "camp-list", "camp-lib", "camp-history"), "workflow": ("wf-list", "workflow"),
           "create": ("create", "templates")}
ALWAYS_VIEWS = ("folder", "help")

_CREATE = ["create", "images", "library", "imglib", "studio", "mstudio", "canvas", "fcanvas", "tvc", "channel", "cast",
           "content", "seedance", "campaign", "workflow", "posts"]
ROLES = {
    "admin": {"label": "Quản trị", "screens": list(SCREENS), "spend": True, "publish": True, "write": True,
              "admin": True, "hint": "Toàn quyền, kể cả Cài đặt, tài khoản AI, công cụ, người dùng"},
    "editor": {"label": "Biên tập", "screens": _CREATE, "spend": True, "publish": False, "write": True, "admin": False,
               "hint": "Tạo nội dung / ảnh / video, lưu nháp — không đăng bài, không quảng cáo, không Cài đặt"},
    "publisher": {"label": "Duyệt & đăng", "screens": ["library", "imglib", "posts", "ads", "adbot", "campaign",
                                                       "content"],
                  "spend": False, "publish": True, "write": True, "admin": False,
                  "hint": "Xem, duyệt, đăng bài, quảng cáo — không tạo mới (không tốn lượt AI)"},
    "viewer": {"label": "Xem", "screens": ["library", "imglib", "posts"], "spend": False, "publish": False,
               "write": False, "admin": False, "hint": "Chỉ xem thư viện, bài đăng, tiến độ"},
}
DEFAULT_LIMITS = {"concurrent": 3, "daily": 0}  # daily 0 = không giới hạn

# ------------------------------------------------------------------ phân loại lệnh API
READ_RE = re.compile(
    r"^(bootstrap|system_progress|screen_locks|app_busy|task_logs|hyperframes_status|whiteboard_status|"
    r"whiteboard_read_srt|transition_sound_preview|list_\w+|get_\w+)$"
    r"|_(state|list|get|meta|status|logs?|history|library|overview|tasks|sources|preview|thumbs|info|options|models|"
    r"models_get|presets|lists|templates|check|env|accounts|quota|interests|report|runs|run_get|lock_state|chats|"
    r"kinds|ref_thumbs|live_preview|voice_preview|desktop_path|page_posts|prompts|heygen_lists|chat_state)$")
ADMIN_PREFIX = ("settings_", "save_settings", "license_", "llm_", "profiles_", "browser_login", "rview_", "setup_", "mcp_",
                "fb_", "app_refresh", "users_", "web_access_", "zalo_", "offer_answer",
                "update_", "ngrok_", "srv_", "srvsetup_")  # ⬆ cập nhật app, 🌍 ngrok, 🖥 máy chủ: chỉ Quản trị
SCREEN_PREFIX = (("fcanvas_", "fcanvas"), ("canvas_", "canvas"), ("cast_", "cast"), ("ch_", "channel"),
                 ("content_", "content"), ("mstudio_", "mstudio"), ("mhub_", "mstudio"), ("studio_", "studio"),
                 ("hyperframes_", "studio"), ("whiteboard_", "studio"), ("transition_sound_", "studio"),
                 ("tvc_", "tvc"), ("wf_", "workflow"), ("camp_", "campaign"), ("campaign_", "campaign"),
                 ("seedance_", "seedance"), ("adbot_", "adbot"), ("adchat_", "adbot"), ("adreq_", "adbot"),
                 ("ads_", "ads"), ("post_", "posts"))
SCREEN_EXACT = {"start_job": "create", "rerender_scene": "create", "save_scene_html": "create", "cancel_job": "create",
                "clear_tasks": "create", "start_image_job": "images", "cancel_image_job": "images",
                "search_pinterest": "images", "delete_video": "library", "open_video": "library",
                "open_video_folder": "library", "delete_images": "imglib", "open_images_folder": "imglib"}
COMMON = {"system_cancel", "pick_files", "open_output_dir", "open_url"}  # ai đăng nhập cũng dùng được
_CANVAS_SPEND = ("generate", "run_flow", "task_create", "task_resume", "task_parallel", "enhance", "upscale",
                 "assist_send", "assist_auto", "qc", "story_analyze", "analyze_dialogue", "auto_split", "schedule")
SPEND = {
    "start_job", "rerender_scene", "start_image_job", "cast_generate", "cast_describe", "ch_run", "ch_chat",
    "content_generate", "content_from_link", "studio_start", "studio_resume_all", "studio_analyze_video",
    "studio_kind_from_video", "mstudio_start", "mstudio_resume_all", "mstudio_analyze_video", "mhub_add",
    "mhub_approve", "mhub_script", "mhub_ladi_scripts", "mhub_sample_scripts", "mhub_resume", "seedance_action",
    "tvc_chat_send", "tvc_auto_start", "campaign_create", "campaign_resume", "campaign_rerun_from", "campaign_redraw",
    "campaign_remake_video", "campaign_rewrite_content", "campaign_pick_idea", "campaign_answer", "wf_run",
    "wf_run_node", "wf_test_plan", "adbot_chat", "adchat_send",
    *(f"{p}_{s}" for p in ("canvas", "fcanvas") for s in _CANVAS_SPEND),
}
PUBLISH = {"fb_post", "post_publish", "post_publish_now", "post_schedule", "campaign_publish", "ads_create_boost",
           "ads_set_status", "ads_set_budget", "adbot_submit", "adbot_approve", "adreq_execute", "canvas_approve",
           "fcanvas_approve", "wf_approve"}
FB_SELF = {"fbme_connect", "fbme_reload", "fbme_logout"}  # 📣 người dùng web tự kết nối Facebook của mình
CANCEL = {"system_cancel", "cancel_job", "cancel_image_job", "studio_cancel", "mstudio_cancel", "campaign_cancel",
          "wf_cancel", "cast_cancel", "canvas_task_cancel", "fcanvas_task_cancel", "mhub_post_cancel"}

# ------------------------------------------------------------------ thao tác trong màn
# Quyền mỗi màn = có dùng màn (xem) + các thao tác: edit (tạo & sửa), spend (tạo bằng AI, tốn lượt), publish (đăng / QC).
# Lưu: screens = None (theo vai trò) | [màn…] (bản cũ: thao tác theo vai trò) | {màn: [thao tác…]} (phân chi tiết).
ACTIONS = {"edit": "Tạo & sửa", "spend": "Tạo bằng AI (tốn lượt)", "publish": "Đăng bài / Quảng cáo"}
# lệnh có tiền tố cấu hình nhưng là chức năng NGAY TRONG màn làm việc → tính theo màn đó (thao tác "edit")
ADMIN_IN_SCREEN = {"browser_login": "seedance", "zalo_send_claude": "adbot"}
SEEDANCE_LOGIN = ("dola_browser", "doubao_browser")  # browser_login từ màn Seedance chỉ mở đăng nhập các trang này
_applicable: dict | None = None


def applicable() -> dict:
    """{màn: [thao tác có trong màn]} — suy ra từ danh sách lệnh tốn lượt / đăng bài."""
    global _applicable
    if _applicable is None:
        out = {s: {"edit"} for s in SCREENS}
        for n in SPEND:
            if screen_of(n) in out:
                out[screen_of(n)].add("spend")
        for n in PUBLISH:
            if screen_of(n) in out:
                out[screen_of(n)].add("publish")
        out["tvc"].add("publish")  # thẻ "Đăng lên Fanpage" / phiếu "Tự đăng" của Trợ lý TVC
        _applicable = {s: [a for a in ACTIONS if a in v] for s, v in out.items()}
    return _applicable


def _role_acts(role: dict) -> list:
    return [a for a, flag in (("edit", "write"), ("spend", "spend"), ("publish", "publish")) if role[flag]]


def norm_perms(screens, role_key: str) -> dict:
    """Quyền theo màn {màn: [thao tác]} từ dữ liệu lưu (None / list cũ / dict) + vai trò."""
    role = ROLES.get(role_key) or ROLES["viewer"]
    app_ = applicable()
    if role["admin"]:
        return {s: list(app_[s]) for s in SCREENS}
    if isinstance(screens, dict):
        return {s: [a for a in ACTIONS if a in (screens.get(s) or []) and a in app_[s]] for s in SCREENS if s in screens}
    ra = _role_acts(role)
    keys = role["screens"] if screens is None else [s for s in screens if s in SCREENS]
    return {s: [a for a in ra if a in app_[s]] for s in keys}


def is_read(name: str) -> bool:
    if name in PUBLISH or name in SPEND or "clear" in name:  # VD ads_set_status, clear_tasks, mcp_clear_logs là GHI
        return False
    return bool(READ_RE.search(name))


# lệnh đọc của nhóm cấu hình mà màn khác cần (trạng thái Fanpage, model trình duyệt, hồ sơ Chrome…) — còn lại chỉ Quản trị
ADMIN_READ_OK = {"fb_state", "llm_cli_status", "profiles_list", "settings_lock_state", "setup_state", "zalo_state",
                 "mcp_server_state"}


def screen_of(name: str) -> str | None:
    if name in SCREEN_EXACT:
        return SCREEN_EXACT[name]
    for prefix, screen in SCREEN_PREFIX:
        if name.startswith(prefix):
            return screen
    return None


def is_admin_only(name: str) -> bool:
    return name.startswith(ADMIN_PREFIX)


def is_publish(name: str, args: list) -> bool:
    if name in PUBLISH:
        return True
    if name == "tvc_chat_answer" and len(args) > 1 and isinstance(args[1], dict) and args[1].get("publish"):
        return True  # thẻ "Đăng lên Fanpage" của Trợ lý TVC
    if name == "tvc_auto_start" and len(args) > 1 and isinstance(args[1], dict) and args[1].get("fb_autopost"):
        return True  # phiếu tự động có tick "Tự đăng"
    return False


# ------------------------------------------------------------------ không gian riêng (theo luồng)
# Mỗi tài khoản có không gian riêng: tệp kết quả ở <thư mục video>/_users/<tên>/, dữ liệu app ở <DATA_DIR>/.../_users/<tên>/
# (ScopedPath). "" = không gian Máy chủ (cửa sổ app — dữ liệu cũ giữ nguyên chỗ). Không gian của luồng đang chạy:
#   người dùng web của lệnh (set_current; Quản trị có thể "xem không gian của" người khác)
#   > chủ tác vụ (set_task_owner — luồng tác vụ / việc chạy nền của 1 người)
#   > cửa sổ app (mark_host — đang xem không gian nào, mặc định Máy chủ) > "".
# Luồng con (threading.Thread) kế thừa không gian của luồng tạo ra nó.
USERS_DIR = "_users"
_ctx = threading.local()
_host = {"view": ""}       # cửa sổ app đang xem không gian của ai
_view_as: dict[str, str] = {}  # Quản trị web → không gian đang xem


def set_current(user: dict | None) -> None:
    _ctx.user = user


def current() -> dict | None:
    """Người dùng web đang gọi lệnh ở luồng này (None = cửa sổ app trên máy chủ / luồng nền)."""
    return getattr(_ctx, "user", None)


def set_task_owner(name: str | None) -> None:
    """name = không gian của tác vụ ("" = Máy chủ); None = bỏ."""
    _ctx.owner = name


def mark_host(on: bool = True) -> None:
    _ctx.host = on


def space() -> str:
    u = current()
    if u:
        name = u["username"]
        if name in _view_as and perms(u)["admin"]:
            return _view_as[name]
        return name
    owner = getattr(_ctx, "owner", None)
    if owner is not None:
        return owner
    if getattr(_ctx, "host", False):
        return _host["view"]
    return ""


def event_space() -> str | None:
    """Không gian của sự kiện đang phát: None = sự kiện hệ thống (luồng nền không thuộc ai) → gửi mọi người."""
    if current() is None and getattr(_ctx, "owner", None) is None and not getattr(_ctx, "host", False):
        return None
    return space()


def viewing(username: str, admin: bool) -> str:
    """Không gian mà người dùng web đang xem (Quản trị có thể đang xem không gian người khác)."""
    return _view_as.get(username, username) if admin else username


def owner_name() -> str:
    """Không gian (= người sở hữu) cho thứ đang được tạo ở luồng này ("" = Máy chủ)."""
    return space()


def set_view(target: str) -> str:
    """Cửa sổ app / Quản trị web chuyển sang xem không gian của target ("" = Máy chủ)."""
    target = str(target or "").strip().lower()
    if target and store().get(target) is None:
        raise UserError(f"Không có người dùng “{target}”")
    u = current()
    if u:
        if not perms(u)["admin"]:
            raise UserError("Chỉ Quản trị xem được không gian của người khác")
        if target == u["username"]:
            _view_as.pop(target, None)
        else:
            _view_as[u["username"]] = target
    else:
        _host["view"] = target
    return space()


class as_space:
    """with as_space("lan"): … — việc nền (lịch đăng bài, lịch Canvas…) chạy trong không gian của 1 người."""

    def __init__(self, name: str) -> None:
        self.name = name

    def __enter__(self):
        self.prev = (getattr(_ctx, "user", None), getattr(_ctx, "owner", None))
        _ctx.user, _ctx.owner = None, self.name
        return self

    def __exit__(self, *exc) -> None:
        _ctx.user, _ctx.owner = self.prev


def all_spaces() -> list[str]:
    """Máy chủ + mọi tài khoản (để việc nền quét hết)."""
    return [""] + sorted(store().users)


def scoped(base) -> "Path":
    from pathlib import Path

    sp = space()
    return Path(base) / USERS_DIR / sp if sp else Path(base)


class ScopedPath(os.PathLike):
    """Đường dẫn tự trỏ vào không gian của luồng đang chạy mỗi lần dùng: STORE = ScopedPath(DATA_DIR / "cast")
    → Máy chủ: DATA_DIR/cast; Lan: DATA_DIR/cast/_users/lan. Dùng như Path (/, .mkdir, .is_file, Path(x)…)."""

    def __init__(self, base, *rel) -> None:
        from pathlib import Path

        self.base, self.rel = Path(base), rel  # rel: tên file trong thư mục (VD "posts.json")

    def _p(self):
        return scoped(self.base).joinpath(*self.rel)

    def __fspath__(self) -> str:
        return str(self._p())

    def __str__(self) -> str:
        return str(self._p())

    def __repr__(self) -> str:
        return f"ScopedPath({self.base!r})"

    def __truediv__(self, other):
        return self._p() / other

    def __getattr__(self, name):
        if name in ("base", "rel"):
            raise AttributeError(name)
        return getattr(self._p(), name)

    def __eq__(self, other) -> bool:
        return self._p() == (other._p() if isinstance(other, ScopedPath) else other)

    def __hash__(self) -> int:
        return hash(self.base)


def _install_thread_inherit() -> None:
    """Luồng con kế thừa người dùng / chủ tác vụ / cửa sổ app của luồng tạo ra nó (tác vụ chạy song song nhiều luồng
    vẫn lưu đúng không gian)."""
    if getattr(threading.Thread, "_va_inherit", False):
        return
    orig_start = threading.Thread.start

    def start(self, *a, **kw):
        snap = (getattr(_ctx, "user", None), getattr(_ctx, "owner", None), getattr(_ctx, "host", False))
        if snap != (None, None, False):
            run = self.run

            def wrapped_run():
                _ctx.user, _ctx.owner, _ctx.host = snap
                run()
            self.run = wrapped_run
        return orig_start(self, *a, **kw)

    threading.Thread.start = start
    threading.Thread._va_inherit = True


_install_thread_inherit()


# ------------------------------------------------------------------ kho tài khoản
def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _hash(password: str, salt: str, it: int = PBKDF2_ITER) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), it).hex()


class UserError(Exception):
    pass


class UserStore:
    def __init__(self, folder) -> None:
        self.folder = folder
        self._lock = threading.RLock()
        self._data = self._read("users.json", {"users": {}})
        self._data.setdefault("users", {})
        self._usage = self._read("usage.json", {})
        # 👥 nhóm: {id: {name, role, screens: None|[..], limits, created}} — thành viên dùng quyền của nhóm (trừ "own")
        self._groups = self._read("groups.json", {})

    def _read(self, name: str, default):
        try:
            data = json.loads((self.folder / name).read_text("utf-8"))
            return data if isinstance(data, type(default)) else default
        except (OSError, ValueError):
            return default

    def _write(self, name: str, data) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / f"{name}.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(self.folder / name)

    def _save(self) -> None:
        self._write("users.json", self._data)

    # ---- đọc
    @property
    def users(self) -> dict:
        return self._data["users"]

    def get(self, username: str) -> dict | None:
        key = str(username or "").strip().lower()
        u = self.users.get(key)
        return {**u, "username": key} if u else None

    @property
    def groups(self) -> dict:
        return self._groups

    def public(self, username: str) -> dict:
        """Thông tin hiển thị: role / screens / limits là quyền THỰC TẾ (theo nhóm nếu có); cfg = cấu hình riêng."""
        u = self.get(username) or {}
        e = effective(u, self._groups)
        p = perms(u, self._groups)
        name = u.get("username", "")
        gid = e["group"]
        return {"username": name, "name": u.get("name") or name,
                "role": e["role"], "role_label": ROLES.get(e["role"], {}).get("label", ""),
                "screens": sorted(p["screens"]), "acts": p["acts"],
                "custom_screens": e["screens"] is not None and not p["admin"],
                "spend": p["spend"], "publish": p["publish"], "write": p["write"], "admin": p["admin"],
                "disabled": bool(u.get("disabled")), "limits": e["limits"],
                "pages": None if p["admin"] or e["pages"] is None  # 📣 thực tế: None = tất cả page
                else list(dict.fromkeys([*e["pages"], *(u.get("fb_pages") or [])])),
                "fb_pages": list(u.get("fb_pages") or []),  # page tự kết nối bằng Facebook của mình
                "group": u.get("group") if u.get("group") in self._groups else None,
                "group_name": (self._groups.get(u.get("group")) or {}).get("name", ""), "own": bool(u.get("own")),
                "by_group": bool(gid),  # đang dùng quyền của nhóm
                "cfg": {"role": u.get("role") or "viewer",  # quyền riêng; screens: None = theo vai trò, còn lại = dict
                        "screens": None if u.get("screens") is None else norm_perms(u.get("screens"), u.get("role")),
                        "limits": {**DEFAULT_LIMITS, **(u.get("limits") or {})}, "pages": u.get("pages")},
                "has_password": bool(u.get("pw")), "created": u.get("created", ""), "today": self.today(name),
                "views": views(p)}

    def list(self) -> list[dict]:
        with self._lock:
            return [self.public(n) for n in sorted(self.users)]

    def groups_list(self) -> "list[dict]":  # chuỗi: trong lớp, "list" là phương thức list() ở trên
        with self._lock:
            out = []
            for gid, g in sorted(self._groups.items(), key=lambda kv: str(kv[1].get("name", "")).lower()):
                role = ROLES.get(g.get("role")) or ROLES["viewer"]
                acts = norm_perms(g.get("screens"), g.get("role"))
                out.append({"id": gid, "name": g.get("name", ""), "role": g.get("role", "viewer"),
                            "role_label": role["label"], "admin": role["admin"], "screens": sorted(acts),
                            "acts": acts, "custom_screens": g.get("screens") is not None and not role["admin"],
                            "cfg": {"role": g.get("role", "viewer"),
                                    "screens": None if g.get("screens") is None
                                    else norm_perms(g.get("screens"), g.get("role")),
                                    "limits": {**DEFAULT_LIMITS, **(g.get("limits") or {})},
                                    "pages": g.get("pages")},
                            "limits": {**DEFAULT_LIMITS, **(g.get("limits") or {})},
                            "pages": None if role["admin"] else g.get("pages"),
                            "members": sorted(n for n, u in self.users.items() if u.get("group") == gid),
                            "created": g.get("created", "")})
            return out

    def has_admin_password(self) -> bool:
        return any(effective(u, self._groups)["role"] == "admin" and u.get("pw") and not u.get("disabled")
                   for u in self.users.values())

    @staticmethod
    def _perm_fields(target: dict, data: dict) -> None:
        """role / screens / limits từ data → target (dùng chung cho người dùng và nhóm)."""
        if "role" in data:
            if data["role"] not in ROLES:
                raise UserError("Vai trò không hợp lệ")
            target["role"] = data["role"]
        if "screens" in data:
            s = data["screens"]
            if s is None:
                target["screens"] = None
            elif isinstance(s, dict):  # phân chi tiết: {màn: [thao tác]}
                target["screens"] = {k: [a for a in ACTIONS if a in (v or [])] for k, v in s.items() if k in SCREENS}
            else:
                target["screens"] = [x for x in dict.fromkeys(s or []) if x in SCREENS]
        if target.get("role") == "admin":
            target["screens"] = None  # Quản trị luôn mọi màn — không giữ danh sách tuỳ chỉnh
        if "pages" in data:  # 📣 Fanpage được dùng: None = tất cả, [id…] = chỉ các page này
            pg = data["pages"]
            target["pages"] = None if pg is None else [str(x) for x in dict.fromkeys(pg or []) if str(x).strip()][:500]
        if "limits" in data:
            lim = {**DEFAULT_LIMITS, **(target.get("limits") or {})}
            for k in DEFAULT_LIMITS:
                if k in (data["limits"] or {}):
                    try:
                        lim[k] = max(0, min(999, int(data["limits"][k])))
                    except (TypeError, ValueError) as exc:
                        raise UserError("Giới hạn phải là số") from exc
            target["limits"] = lim

    # ---- nhóm
    def save_group(self, gid: str, data: dict) -> dict:
        """Tạo (gid rỗng) / sửa nhóm: name, role, screens (None = theo vai trò), limits."""
        gid = str(gid or "").strip()
        data = dict(data or {})
        with self._lock:
            if gid:
                if gid not in self._groups:
                    raise UserError("Không có nhóm này")
                g = dict(self._groups[gid])
            else:
                gid = f"g{secrets.token_hex(4)}"
                g = {"name": "", "role": "editor", "screens": None, "limits": dict(DEFAULT_LIMITS), "pages": [],
                     "created": _now()}  # 📣 nhóm mới: chưa cấp page nào
            if "name" in data or not g["name"]:
                name = str(data.get("name") or "").strip()[:40]
                if not name:
                    raise UserError("Nhập tên nhóm")
                if any(k != gid and str(v.get("name", "")).lower() == name.lower() for k, v in self._groups.items()):
                    raise UserError(f"Đã có nhóm “{name}”")
                g["name"] = name
            self._perm_fields(g, data)
            groups = {**self._groups, gid: g}
            self._guard_admin("", None, groups)
            self._groups = groups
            self._write("groups.json", self._groups)
        return {"id": gid, **g}

    def delete_group(self, gid: str) -> "list[str]":
        """Xoá nhóm → thành viên quay về quyền riêng của họ. Trả về tên các thành viên."""
        gid = str(gid or "").strip()
        with self._lock:
            if gid not in self._groups:
                raise UserError("Không có nhóm này")
            groups = {k: v for k, v in self._groups.items() if k != gid}
            members = [n for n, u in self.users.items() if u.get("group") == gid]
            users_new = {n: ({**u, "group": None, "own": False} if n in members else u) for n, u in self.users.items()}
            rest = {k: v for k, v in users_new.items()}
            if rest and not any(effective(v, groups)["role"] == "admin" and not v.get("disabled") for v in rest.values()):
                raise UserError("Xoá nhóm này sẽ không còn Quản trị nào — đổi quyền riêng của thành viên trước")
            self._data["users"] = users_new
            self._groups = groups
            self._save()
            self._write("groups.json", self._groups)
            return members

    def set_fb_pages(self, username: str, ids: list) -> None:
        """📣 Page người dùng tự kết nối bằng Facebook của mình (Facebook của tôi)."""
        username = str(username or "").strip().lower()
        with self._lock:
            if username in self.users:
                self.users[username]["fb_pages"] = [str(x) for x in dict.fromkeys(ids or [])]
                self._save()

    # ---- 📣 phân page theo chiều ngược: 1 page → các người / nhóm được dùng
    def set_page_access(self, page_id: str, users: list, groups: list, all_ids: list) -> None:
        """Người / nhóm trong danh sách được dùng page_id, còn lại bỏ page này. Chỉ áp cho nơi tự quyết page: nhóm (vai trò
        không phải Quản trị) và người không thuộc nhóm / "chỉnh riêng"; người theo nhóm đổi qua nhóm. Đang "tất cả page"
        mà bị bỏ → chuyển thành mọi page còn lại (all_ids)."""
        page_id = str(page_id or "")
        if not page_id:
            raise UserError("Thiếu page")
        want_u, want_g = {str(x) for x in users or []}, {str(x) for x in groups or []}
        rest = [str(x) for x in all_ids or [] if str(x) != page_id]

        def apply(cur, want: bool):
            if cur is None:
                return None if want else list(rest)
            cur = [x for x in cur if x != page_id]
            return cur + [page_id] if want else cur

        with self._lock:
            for gid, g in self._groups.items():
                if not (ROLES.get(g.get("role")) or ROLES["viewer"])["admin"]:
                    g["pages"] = apply(g.get("pages"), gid in want_g)
            for name, u in self.users.items():
                if (u.get("group") in self._groups and not u.get("own")) or effective(u, self._groups)["role"] == "admin":
                    continue
                u["pages"] = apply(u.get("pages"), name in want_u)
            self._save()
            self._write("groups.json", self._groups)

    # ---- ghi
    def save(self, username: str, data: dict, create: bool = False) -> dict:
        """Tạo (create=True) / sửa: name, role, screens (None = theo vai trò), limits, disabled, password (khi tạo)."""
        username = str(username or "").strip().lower()
        data = dict(data or {})
        with self._lock:
            exists = username in self.users
            if create:
                if not NAME_RE.match(username):
                    raise UserError("Tên đăng nhập 3–32 ký tự: chữ thường không dấu, số, dấu . _ -")
                if exists:
                    raise UserError(f"Đã có người dùng “{username}”")
                if len(str(data.get("password") or "")) < 6:
                    raise UserError("Mật khẩu cần ít nhất 6 ký tự")
                u = {"name": "", "role": "editor", "screens": None, "disabled": False, "limits": dict(DEFAULT_LIMITS),
                     "pages": [], "created": _now()}  # 📣 người mới: chưa cấp page nào
            else:
                if not exists:
                    raise UserError(f"Không có người dùng “{username}”")
                u = dict(self.users[username])
            if "name" in data:
                u["name"] = str(data.get("name") or "").strip()[:60]
            self._perm_fields(u, data)  # quyền riêng (dùng khi không nhóm / "chỉnh riêng")
            if "group" in data:
                g = data["group"] or None
                if g is not None and g not in self._groups:
                    raise UserError("Nhóm không tồn tại")
                u["group"] = g
            if "own" in data:
                u["own"] = bool(data["own"])
            if not u.get("group"):
                u["own"] = False
            if "disabled" in data:
                u["disabled"] = bool(data["disabled"])
            if create:
                u["pw"] = self._pw(str(data["password"]))
            self._guard_admin(username, u)
            self.users[username] = u
            self._save()
        return self.public(username)

    def _guard_admin(self, username: str, new: dict | None, groups: dict | None = None) -> None:
        """Không được bỏ / khoá Quản trị cuối cùng (còn tài khoản thì phải còn ít nhất 1 Quản trị dùng được).
        Quyền tính theo nhóm (groups = bộ nhóm sau khi đổi, mặc định bộ hiện tại)."""
        groups = self._groups if groups is None else groups
        rest = {k: v for k, v in self.users.items() if k != username}
        if new is not None:
            rest[username] = new
        if rest and not any(effective(v, groups)["role"] == "admin" and not v.get("disabled") for v in rest.values()):
            raise UserError("Phải còn ít nhất 1 tài khoản Quản trị đang hoạt động")

    def _pw(self, password: str) -> dict:
        if len(password) < 6:
            raise UserError("Mật khẩu cần ít nhất 6 ký tự")
        salt = secrets.token_hex(16)
        return {"salt": salt, "hash": _hash(password, salt), "iter": PBKDF2_ITER}

    def set_password(self, username: str, password: str) -> None:
        username = str(username or "").strip().lower()
        with self._lock:
            if username not in self.users:
                raise UserError(f"Không có người dùng “{username}”")
            self.users[username]["pw"] = self._pw(str(password or ""))
            self._save()

    def set_admin_password(self, password: str) -> str:
        """Mật khẩu của tài khoản 'admin' (tạo nếu chưa có) — nút "mật khẩu web" ở khung Giao diện Web."""
        with self._lock:
            if "admin" not in self.users:
                pw = self._pw(str(password or ""))
                self.users["admin"] = {"name": "Quản trị", "role": "admin", "screens": None, "disabled": False,
                                       "limits": dict(DEFAULT_LIMITS), "created": _now(), "pw": pw}
                self._save()
            else:
                self.set_password("admin", password)
        return "admin"

    def import_admin_hash(self, pw: dict) -> None:
        """Chuyển mật khẩu web chung (bản trước) thành tài khoản 'admin'."""
        with self._lock:
            if self.users or not isinstance(pw, dict) or not pw.get("hash"):
                return
            self.users["admin"] = {"name": "Quản trị", "role": "admin", "screens": None, "disabled": False,
                                   "limits": dict(DEFAULT_LIMITS), "created": _now(), "pw": dict(pw)}
            self._save()

    def delete(self, username: str) -> None:
        username = str(username or "").strip().lower()
        with self._lock:
            if username not in self.users:
                raise UserError(f"Không có người dùng “{username}”")
            self._guard_admin(username, None)
            del self.users[username]
            self._save()

    def check(self, username: str, password: str) -> dict | None:
        u = self.get(username)
        pw = (u or {}).get("pw") or {}
        if not u or not pw:
            _hash(str(password or ""), "00" * 16)  # giữ thời gian trả lời như nhau (không đoán được tên có tồn tại)
            return None
        ok = hmac.compare_digest(_hash(str(password or ""), pw["salt"], int(pw.get("iter") or PBKDF2_ITER)), pw["hash"])
        return u if ok and not u.get("disabled") else None

    # ---- số lượt theo ngày
    def today(self, username: str) -> int:
        return int((self._usage.get(datetime.now().strftime("%Y-%m-%d")) or {}).get(username, 0))

    def record(self, username: str, n: int = 1) -> None:
        if not username:
            return
        day = datetime.now().strftime("%Y-%m-%d")
        with self._lock:
            bucket = self._usage.setdefault(day, {})
            bucket[username] = int(bucket.get(username, 0)) + n
            cut = (datetime.now() - timedelta(days=31)).strftime("%Y-%m-%d")
            for d in [d for d in self._usage if d < cut]:
                del self._usage[d]
            self._write("usage.json", self._usage)


def effective(u: dict | None, groups: dict | None = None) -> dict:
    """Vai trò / màn / giới hạn thực tế của tài khoản: thuộc nhóm (và không "chỉnh riêng") → của nhóm; còn lại → của
    chính tài khoản. {role, screens: None|[..], limits, group: id nhóm đang áp dụng | None}."""
    u = u or {}
    gid = u.get("group")
    if gid and not u.get("own"):
        g = (store().groups if groups is None else groups).get(gid)
        if g:
            return {"role": g.get("role") or "viewer", "screens": g.get("screens"),
                    "limits": {**DEFAULT_LIMITS, **(g.get("limits") or {})}, "pages": g.get("pages"), "group": gid}
    return {"role": u.get("role") or "viewer", "screens": u.get("screens"),
            "limits": {**DEFAULT_LIMITS, **(u.get("limits") or {})}, "pages": u.get("pages"), "group": None}


def limits_of(u: dict | None) -> dict:
    return effective(u)["limits"]


def perms(u: dict | None, groups: dict | None = None) -> dict:
    """Quyền thực tế: {screens, spend, publish, write, admin} (theo nhóm nếu có). None (cửa sổ app) = toàn quyền."""
    if u is None:
        return {"screens": set(SCREENS), "acts": norm_perms(None, "admin"), "spend": True, "publish": True,
                "write": True, "admin": True}
    e = effective(u, groups)
    role = ROLES.get(e["role"]) or ROLES["viewer"]
    acts = norm_perms(e["screens"], e["role"])
    flat = {a for v in acts.values() for a in v}
    return {"screens": set(acts), "acts": acts, "spend": "spend" in flat, "publish": "publish" in flat,
            "write": bool(flat), "admin": role["admin"]}


_DELETED = {"role": "viewer", "screens": {}, "pages": []}  # chủ tác vụ không còn tài khoản → không dùng page nào


def acting_user() -> dict | None:
    """Người đang hành động ở luồng này: người dùng web của lệnh, hoặc chủ tác vụ nền (lịch đăng, Canvas, Workflow…).
    None = cửa sổ app / Máy chủ (toàn quyền)."""
    u = current()
    if u is not None:
        return u
    owner = getattr(_ctx, "owner", None)
    if not owner:
        return None
    return store().get(owner) or _DELETED


def page_ids(u: dict | None = ...) -> set | None:
    """📣 Page được dùng: None = tất cả (Máy chủ / Quản trị / "tất cả page"); set = chỉ các page này."""
    if u is ...:
        u = acting_user()
    if u is None or perms(u)["admin"]:
        return None
    pages = effective(u)["pages"]
    # + page người này tự kết nối bằng Facebook của mình (luôn dùng được, kể cả khi theo nhóm)
    return None if pages is None else {str(x) for x in pages} | {str(x) for x in u.get("fb_pages") or []}


def page_denied(ids, names: dict | None = None, u: dict | None = ...) -> str:
    """"" = được dùng mọi page trong ids; còn lại = lý do từ chối."""
    allowed = page_ids(u)
    if allowed is None:
        return ""
    bad = [str(i) for i in (ids or []) if str(i) and str(i) not in allowed]
    if not bad:
        return ""
    label = ", ".join(f"“{(names or {}).get(b) or b}”" for b in bad[:3])
    return f"Bạn chưa được cấp quyền dùng page {label} — nhờ Quản trị cấp ở màn Người dùng"


# lệnh web có chọn page: tên lệnh → hàm lấy danh sách page id từ args
PAGE_ARGS = {
    "fb_post": lambda a: a[:1],
    "post_publish": lambda a: list(a[1] or []) if len(a) > 1 else [],
    "post_schedule": lambda a: list(a[1] or []) if len(a) > 1 else [],
    "canvas_approve": lambda a: a[4:5],
    "fcanvas_approve": lambda a: a[4:5],
    "ads_page_posts": lambda a: a[:1],
    "ads_create_boost": lambda a: [(a[0] or {}).get("page_id", "")] if a and isinstance(a[0], dict) else [],
}


def views(p: dict) -> list[str]:
    """data-view được hiện ở thanh bên / thanh trên cho quyền p."""
    out = list(ALWAYS_VIEWS)
    for s in p["screens"]:
        out += VIEW_OF.get(s, (s,))
    if p["admin"]:
        out += ADMIN_VIEWS
    return sorted(set(out))


# ------------------------------------------------------------------ form đang soạn: lưu RIÊNG từng không gian
# (Máy chủ giữ trong Cài đặt như cũ; tài khoản web → <DATA_DIR>/prefs/_users/<tên>/prefs.json — người này không ghi đè
# form của người kia, tài khoản không phải Quản trị cũng lưu được)
PREF_KEYS = ("last_form", "last_image_form", "content_form")


def is_pref_save(args: list) -> bool:
    v = args[0] if args else None
    return isinstance(v, dict) and bool(v) and all(k in PREF_KEYS for k in v)


def _prefs_file():
    from .paths import DATA_DIR

    return scoped(DATA_DIR / "prefs") / "prefs.json"


def prefs_get() -> dict:
    """Form riêng của không gian đang dùng ({} = Máy chủ / chưa có)."""
    if not space():
        return {}
    try:
        data = json.loads(_prefs_file().read_text("utf-8"))
        return {k: v for k, v in data.items() if k in PREF_KEYS} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


_prefs_lock = threading.Lock()


def prefs_set(values: dict) -> dict:
    with _prefs_lock:
        data = prefs_get()
        data.update({k: v for k, v in (values or {}).items() if k in PREF_KEYS})
        f = _prefs_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        tmp.replace(f)
        return data


def check_call(u: dict | None, name: str, args: list) -> str:
    """"" = được phép; còn lại = lý do từ chối (hiện cho người dùng)."""
    p = perms(u)
    if p["admin"]:
        return ""
    if name == "save_settings" and is_pref_save(args):  # form đang soạn của chính mình (lưu riêng từng tài khoản)
        return ""
    if name in FB_SELF:  # 📣 Facebook của tôi: chỉ đụng tới Facebook của chính người này
        return "" if p["publish"] else "Cần quyền đăng bài / quảng cáo ở ít nhất 1 màn để kết nối Facebook"
    if name == "browser_login" and not (args and args[0] in SEEDANCE_LOGIN):
        return "Chỉ tài khoản Quản trị dùng được chức năng này"  # đăng nhập model khác = cấu hình máy chủ
    if name in ADMIN_IN_SCREEN:  # chức năng trong màn làm việc (VD đăng nhập Dola ở Seedance)
        scr = ADMIN_IN_SCREEN[name]
    elif is_admin_only(name):
        return "" if name in ADMIN_READ_OK else "Chỉ tài khoản Quản trị dùng được chức năng này"
    elif is_read(name):
        return ""
    elif name in COMMON:  # huỷ tác vụ / chọn tệp / mở thư mục: ai có thao tác ở màn nào đó đều dùng được
        return "" if p["write"] else "Tài khoản của bạn chỉ được xem"
    else:
        scr = screen_of(name)
        if scr is None:
            return "Chỉ tài khoản Quản trị dùng được chức năng này"
    label = SCREENS.get(scr, scr)
    if scr not in p["screens"]:
        return f"Bạn chưa được cấp quyền dùng “{label}”"
    acts = set(p["acts"].get(scr) or [])
    need = set()
    if is_publish(name, args):
        need.add("publish")
    if name in SPEND:
        need.add("spend")
    if not need:
        need.add("edit")
    if "publish" in need and "publish" not in acts:
        return f"Bạn không có quyền đăng bài / chạy quảng cáo ở “{label}”"
    if "spend" in need and "spend" not in acts:
        return f"Bạn không có quyền tạo bằng AI (tốn lượt) ở “{label}”"
    if "edit" in need and "edit" not in acts:
        return f"Bạn chỉ được xem “{label}”"
    if name in PAGE_ARGS:  # 📣 chọn page chưa được cấp → báo ngay (lúc đăng thật facebook.py cũng chặn lại)
        try:
            ids = [str(x) for x in PAGE_ARGS[name](list(args)) if x]
        except (TypeError, AttributeError, IndexError):
            ids = []
        return page_denied(ids, u=u)
    return ""


def owned_by_other(u: dict, args: list, items: list[dict]) -> bool:
    """Lệnh huỷ / dừng có id thuộc tác vụ của người khác (theo bảng tiến trình)."""
    ids = {str(a) for a in args if isinstance(a, (str, int))}
    mine = other = False
    for i in items:
        if str(i.get("id")) in ids:
            if (i.get("owner") or "") == u["username"]:
                mine = True
            else:
                other = True
    return other and not mine


def filter_progress(res: dict, u: dict) -> dict:
    """Bảng tiến trình cho người dùng thường: chỉ việc của mình."""
    if not isinstance(res, dict) or perms(u)["admin"]:
        return res
    me = u["username"]
    act = [i for i in res.get("active") or [] if (i.get("owner") or "") == me]
    rec = [i for i in res.get("recent") or [] if (i.get("owner") or "") == me]
    return {**res, "active": act, "recent": rec, "running": sum(1 for i in act if i.get("status") == "running"),
            "queued": sum(1 for i in act if i.get("status") == "queued")}


_store = None
_store_lock = threading.Lock()


def store() -> UserStore:
    global _store
    with _store_lock:
        if _store is None or _store.folder != STORE:
            _store = UserStore(STORE)
        return _store
