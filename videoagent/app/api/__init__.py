"""Cầu nối JS ↔ Python cho pywebview (window.pywebview.api.<method>).

Mỗi nhóm tính năng 1 file (mixin), lớp Api ghép tất cả lại — JS gọi giống hệt trước:
  core.py — Khởi tạo, cửa sổ không viền, cài đặt, chọn file / thư mục, đăng nhập trình duyệt, giấy phép
  workflow.py — Workflow kéo thả block (wf_*)
  media.py — Tạo video / hình ảnh, hàng đợi tác vụ, thư viện video / ảnh, sửa khung cảnh HTML
  profiles.py — Profile trình duyệt
  facebook.py — Fanpage Facebook + quản lý bài đăng
  ads.py — Quảng cáo Facebook + Trợ lý quảng cáo Meta
  campaign.py — Chiến dịch (phòng marketing AI) + thư viện chiến dịch
  studio.py — Studio (ý tưởng → storyboard → cảnh → video), whiteboard, SRT
  cast.py — Nhân vật & layout cố định
  content.py — Tạo content bài viết (quản lý + tạo, lấy thông tin từ link)
  system.py — Tiến trình chung của hệ thống (nút ⏳ trên thanh tiêu đề): system_progress / system_cancel
  canvas.py — Canvas (canvas_*): bảng node ảnh / video kiểu Kling Canvas
  channel.py — Trợ lý nuôi kênh (ch_*): Claude điều phối + chấm, model ảnh trình duyệt tạo ảnh từ tài nguyên của kênh
  mcp.py — Kết nối MCP (mcp_*): máy chủ MCP của app, quyền từng công cụ, thử gọi, nhật ký (Trợ lý Canvas đọc dữ liệu)
  common.py — logger, _ok / _fail
"""
import re

from .ads import AdsApi
from .campaign import CampaignApi
from .canvas import CanvasApi
from .cast import CastApi
from .channel import ChannelApi
from .content import ContentApi
from .core import CoreApi
from .facebook import FacebookApi
from .mcp import McpApi
from .mcpserver import McpServerApi
from .media import MediaApi
from .profiles import ProfilesApi
from .studio import StudioApi
from .setup import SetupApi
from .system import SystemApi
from .tvc import TvcApi
from .ngrok import NgrokApi
from .update import UpdateApi
from .users import UsersApi
from .srv import SrvApi
from .webaccess import WebAccessApi
from .workflow import WorkflowApi


class Api(CoreApi, WorkflowApi, MediaApi, ProfilesApi, FacebookApi, AdsApi, CampaignApi, StudioApi,
          CastApi, ContentApi, SystemApi, CanvasApi, ChannelApi, McpApi, TvcApi, SetupApi, McpServerApi,
          WebAccessApi, UsersApi, UpdateApi, NgrokApi, SrvApi):
    """Đối tượng duy nhất đưa cho pywebview (js_api)."""

    def _screen_locked(self, screen: str) -> dict | None:
        """🔒 Màn bị khoá (Cài đặt → Bảo mật → Khoá màn hình) và chưa mở khoá → trả lỗi cho lệnh của màn đó."""
        from .. import users
        from ..config import settings

        if screen != "settings" and users.current() is not None:
            return None  # 👥 tài khoản web: quyền dùng màn đã kiểm theo phân quyền → không hỏi mật khẩu quản trị
        lock = self._admin_lock()
        if screen == "settings":  # 📣 Fanpage nằm trong Cài đặt → cần Cài đặt đang mở khoá (đã đặt mật khẩu)
            if not lock.has_password():
                return None
        elif screen not in (settings.get("locked_screens") or []):
            return None
        if lock.unlocked():
            lock.touch()
            return None
        return {"ok": False, "locked": True, "screen": screen,
                "error": f"Màn “{SCREEN_NAMES.get(screen, screen)}” đang khoá — nhập mật khẩu quản trị để dùng"}

    # ------------------------------------------------------------------ 🗂 không gian riêng từng tài khoản
    def space_state(self) -> dict:
        """Không gian đang dùng + (Quản trị / cửa sổ app) danh sách không gian xem được."""
        from .. import users

        u = users.current()
        admin = users.perms(u)["admin"]
        names = {x["username"]: x["name"] for x in users.store().list()}
        sp = users.space()
        spaces = ([{"id": "", "name": users.OWNER_LABEL}] + [{"id": k, "name": v} for k, v in names.items()]) if admin else []
        return {"ok": True, "space": sp, "name": names.get(sp, users.OWNER_LABEL) if sp else users.OWNER_LABEL,
                "own": (u["username"] if u else "") == sp, "spaces": spaces}

    def space_set(self, target: str) -> dict:
        """Quản trị / cửa sổ app chuyển sang xem không gian của người khác (giao diện tải lại sau đó)."""
        from .. import users

        try:
            users.set_view(target)
        except users.UserError as exc:
            return {"ok": False, "error": str(exc)}
        return self.space_state()

    def space_transfer(self, kind: str, item_id: str, target: str, copy: bool = False) -> dict:
        """Quản trị: chuyển video / bộ ảnh / bài đăng / Canvas / Workflow của không gian đang xem sang không gian target
        (copy=True: chép Canvas / Workflow, giữ bản gốc)."""
        from .. import spaces, users
        from ..config import settings

        if not users.perms(users.current())["admin"]:
            return {"ok": False, "error": "Chỉ Quản trị chuyển được dữ liệu"}
        try:
            to = spaces.transfer(str(kind or ""), str(item_id or ""), str(target or ""), settings, self._posts,
                                 copy=bool(copy), canvases={"canvas": self._canvas, "fcanvas": self._fcanvas},
                                 running=set(self._workflows.running_ids()))
        except (spaces.SpaceError, OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 — LibraryError / ImageLibraryError
            return {"ok": False, "error": str(exc)}
        self._emit("space_changed", {"kind": kind})
        return {"ok": True, "target": to}

    def screen_locks(self) -> dict:
        """Danh sách màn bị khoá (giao diện hiện 🔒 và hỏi mật khẩu khi mở)."""
        from ..config import settings

        return {"ok": True, "locked": list(settings.get("locked_screens") or [])}


# 🔒 lệnh backend của từng màn bị chặn khi màn đó khoá (thao tác ghi / dữ liệu nhạy cảm). Lệnh đọc dùng chung với màn
# khác (fb_state, ads_status, ads_accounts…) và đăng bài từ quy trình Canvas / lịch đã duyệt vẫn chạy bình thường.
SCREEN_NAMES = {"settings": "Cài đặt", "ads": "Quảng cáo Facebook", "posts": "Quản lý bài đăng", "tvc": "Trợ lý TVC", "setup": "Cài đặt công cụ", "mcp": "Kết nối MCP", "users": "Người dùng"}
SCREEN_APIS = {
    # 📣 Fanpage Facebook đã chuyển vào Cài đặt → Facebook · Meta: theo khoá Cài đặt
    "settings": ("fb_save_app", "fb_connect_token", "fb_logout", "fb_load_pages", "fb_set_connected", "fb_post"),
    "ads": ("ads_overview", "ads_list", "ads_set_status", "ads_set_budget", "ads_page_posts", "ads_create_boost"),
    "posts": ("post_save", "post_delete", "post_publish", "post_schedule", "post_reject", "post_unschedule",
              "post_publish_now"),
    "tvc": ("tvc_chat_send", "tvc_chat_answer", "tvc_chat_upload", "tvc_chat_delete", "tvc_settings_save",
            "tvc_pick_root", "tvc_ad_cancel", "tvc_chat_hide",
            "tvc_auto_start", "tvc_auto_stop", "tvc_web_images_save"),  # 🎬 Trợ lý TVC
    "users": ("users_create", "users_update", "users_password", "users_delete", "users_group_save",
              "users_group_delete", "users_page_access"),  # 👥 Người dùng
    "setup": ("setup_install", "setup_cancel", "setup_skill_install"),  # 🧰 Cài đặt công cụ
    "mcp": ("mcp_server_set", "mcp_server_add_claude", "mcp_server_copy", "mcp_server_reset_token",
            "mcp_server_clear_log", "mcp_server_approve", "mcp_server_revoke",  # 🔌 Claude điều khiển app
            "web_access_set", "web_access_password", "web_access_logout", "web_access_clear_log",
            "ngrok_set", "ngrok_save", "ngrok_token", "ngrok_clear_token"),  # 🌍 ngrok  # 🌐 Giao diện Web
}


def _guard(screen: str, fn):
    import functools

    @functools.wraps(fn)
    def wrapped(self, *args, **kwargs):
        return self._screen_locked(screen) or fn(self, *args, **kwargs)
    return wrapped


def _host_call(fn):
    """Lệnh từ cửa sổ app (pywebview): chạy trong không gian cửa sổ app đang xem. Lệnh web (đã có người dùng) / luồng
    tác vụ (đã có chủ) giữ nguyên không gian của mình."""
    import functools

    from .. import users

    @functools.wraps(fn)
    def wrapped(self, *args, **kwargs):
        if users.current() is not None or getattr(users._ctx, "owner", None) is not None:
            return fn(self, *args, **kwargs)
        prev = getattr(users._ctx, "host", False)
        users.mark_host(True)
        try:
            return fn(self, *args, **kwargs)
        finally:
            users.mark_host(prev)
    return wrapped


for _screen, _names in SCREEN_APIS.items():
    for _name in _names:
        if hasattr(Api, _name):
            setattr(Api, _name, _guard(_screen, getattr(Api, _name)))

for _name in [n for n in dir(Api) if not n.startswith("_") and callable(getattr(Api, n))]:
    setattr(Api, _name, _host_call(getattr(Api, _name)))


# 📜 nhật ký thao tác (app/audit.py): lệnh đăng bài / quảng cáo / tốn lượt / xoá / quản trị — từ Web, cửa sổ app và MCP
_AUDIT_DESTRUCTIVE = re.compile(r"(^|_)(delete|remove|clear|reset|purge|wipe|drop|trash|logout|kick|revoke)(_|$)")
_AUDIT_SKIP = {"admin_spend_decide", "admin_spend_config", "admin_audit_csv",  # tự ghi chi tiết hơn
               "rview_frame", "rview_input", "setup_check_bg", "llm_cli_job", "llm_cli_node"}  # gọi liên tục / chỉ hỏi


def _audited(name: str) -> bool:
    from .. import users

    if name in _AUDIT_SKIP or name.endswith("_boot"):
        return False
    if name in users.PUBLISH or name in users.SPEND or name in users.FB_SELF or _AUDIT_DESTRUCTIVE.search(name):
        return True
    if name in ("save_settings", "space_transfer", "space_set"):
        return True
    return users.is_admin_only(name) and not users.is_read(name) and name not in users.ADMIN_READ_OK


def _audit_call(name: str, fn):
    import functools

    from .. import audit

    @functools.wraps(fn)
    def wrapped(self, *args, **kwargs):
        # lệnh có mật khẩu / mã (VD mcp_server_reveal_token(mật khẩu)): KHÔNG lấy tham số làm "đối tượng" — args đã che
        # nhưng cột đối tượng trước đây ghi nguyên mật khẩu
        target = "" if audit.SECRET_CALL.search(name) else next(
            (str(a) for a in args if isinstance(a, (str, int)) and not isinstance(a, bool) and str(a) and len(str(a)) <= 120), "")
        try:
            res = fn(self, *args, **kwargs)
        except Exception as exc:
            audit.record(name, target, audit.call_detail(name, args, kwargs), ok=False, error=str(exc))
            raise
        bad = isinstance(res, dict) and res.get("ok") is False
        detail = audit.call_detail(name, args, kwargs)
        inner = res.get("result") if isinstance(res, dict) else None
        if isinstance(res, dict) and (res.get("pending_spend") or (isinstance(inner, dict) and inner.get("pending_spend"))):
            detail["pending_spend"] = True  # lệnh tiêu tiền đã thành yêu cầu duyệt chi
        audit.record(name, target, detail, ok=not bad, error=str(res.get("error") or "") if bad else "")
        return res
    return wrapped


for _name in [n for n in dir(Api) if not n.startswith("_") and callable(getattr(Api, n))]:
    if _audited(_name):  # nằm TRONG _host_call → biết được người ngồi ở cửa sổ app
        _inner = getattr(Api, _name).__wrapped__
        setattr(Api, _name, _host_call(_audit_call(_name, _inner)))

__all__ = ["Api"]
