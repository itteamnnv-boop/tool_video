"""API · Khởi tạo, cửa sổ không viền, cài đặt, chọn file / thư mục, đăng nhập trình duyệt, giấy phép."""
import atexit
import json
import os
import threading
import webview

from ..osutil import open_path
from .. import __version__, api_mode, browser_profiles
from ..config import settings
from ..genres import GENRES
from ..license import LicenseError, LicenseManager
from ..llm.image_engines import DEFAULT_ENGINE as DEFAULT_IMAGE_ENGINE, ENGINES as IMAGE_ENGINES
from ..llm.video_engines import ENGINES
from ..pipeline import ASPECTS
from ..pipeline.image_job import ImageRunner
from ..pipeline.orchestrator import JobRunner
from ..pipeline.tts import RATES, VOICES
from ..posts import PostScheduler, PostStore
from ..templates_registry import registry

from .common import _fail, _ok, log


def _popup_rect(compact: bool = False) -> tuple[int, int, int, int]:
    """Khung cửa sổ popup cho link ngoài: ~70% vùng làm việc (trừ taskbar), căn giữa. Trả về (x, y, rộng, cao).
    compact = khung dọc nhỏ (~520×920, như điện thoại) sát mép phải — xem bài đăng mà vẫn thấy app."""
    try:
        import ctypes
        from ctypes import wintypes

        area = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # SPI_GETWORKAREA
        left, top, sw, sh = area.left, area.top, area.right - area.left, area.bottom - area.top
    except (AttributeError, OSError):
        left, top, sw, sh = 0, 0, 1600, 900
    if compact:
        w, h = min(520, sw), min(920, int(sh * 0.92))
        return left + sw - w - 16, top + (sh - h) // 2, w, h
    w, h = max(900, int(sw * 0.7)), max(640, int(sh * 0.78))
    w, h = min(w, sw), min(h, sh)
    return left + (sw - w) // 2, top + (sh - h) // 2, w, h


# hộp chọn tệp (pick_files) — 🌐 Giao diện Web dùng cùng bảng này để giới hạn đuôi tệp được tải lên
PICK_TYPES = {
    "layout": ("Layout mẫu (*.png;*.jpg;*.jpeg;*.webp;*.html;*.htm)",),
    # pywebview chỉ nhận mô tả gồm chữ/số/khoảng trắng (không có "/", "-"...)
    "products": ("Ảnh và video (*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.webm;*.m4v)",),
    "image": ("Ảnh (*.png;*.jpg;*.jpeg;*.webp)",),
    "image_or_video": ("Ảnh và video (*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.webm;*.m4v)",),
    "video": ("Video (*.mp4;*.mov;*.webm;*.m4v)",),
    "videos": ("Video (*.mp4;*.mov;*.webm;*.m4v)",),
    "images_multi": ("Ảnh (*.png;*.jpg;*.jpeg;*.webp)",),
    "media": ("Ảnh và video (*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.webm;*.m4v)",),
    "srt": ("Phụ đề SRT (*.srt)",),
    "skill": ("Skill Claude (*.skill;*.zip)",),
    "backup": ("Ban sao luu (*.zip)",),  # 💾 khôi phục Canvas / Workflow
    "audio": ("Âm thanh (*.mp3;*.wav;*.m4a;*.aac;*.ogg;*.flac)",),
    "audios": ("Âm thanh (*.mp3;*.wav;*.m4a;*.aac;*.ogg;*.flac)",),
    "docs": ("Tài liệu (*.txt;*.md;*.csv;*.json;*.docx;*.srt;*.vtt)",),
    "cast_refs": ("Ảnh và ghi chú (*.png;*.jpg;*.jpeg;*.webp;*.txt;*.md)",),
    "sheet": ("Bang tinh Excel hoac CSV (*.xlsx;*.csv)",),  # 🏷 nhập danh mục sản phẩm
    "assist": ("Ảnh video và tài liệu (*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.webm;*.m4v;*.txt;*.md;*.csv;*.json;*.docx;*.srt;*.vtt)",),
}
PICK_MULTI = ("products", "images_multi", "docs", "videos", "cast_refs", "assist", "audios")


class CoreApi:
    def __init__(self) -> None:
        self._window = None
        if os.name == "nt":  # trả lại nút taskbar cho Chrome bị bản cũ ẩn nhầm (ô nhỏ góc màn hình) — chạy nền, 1 lần
            from ..llm.browser_chat import _hide_offscreen_from_taskbar
            threading.Thread(target=_hide_offscreen_from_taskbar, daemon=True, name="taskbar-repair").start()
        self._license = LicenseManager(settings, on_change=lambda st: self._emit("license", st))
        self._runner = JobRunner(settings, self._license, self._emit)
        from ..llm import offers  # model trình duyệt đề xuất / hỏi lại → form duyệt hoặc tự đồng ý

        offers.configure(settings, self._emit)
        self._images = ImageRunner(settings, self._license, self._emit)
        from .. import secret_store
        from ..paths import DATA_DIR

        for folder in (DATA_DIR, DATA_DIR / "mcp", DATA_DIR / "zalo"):  # 🔒 bản sao trước khi mã hoá: giữ 7 ngày
            secret_store.prune_backups(folder)
        from ..facebook import FacebookManager
        self._facebook = FacebookManager()
        from ..facebook_ads import AdsManager
        self._ads = AdsManager(self._facebook)
        from .. import ad_spend

        ad_spend.bind(self._ads, self._emit)  # 💰 Quản trị duyệt chi → app gửi lệnh bật / đổi ngân sách
        from .. import post_review

        post_review.bind(lambda: self._emit_all("post_review_changed", {}))  # 📝 số bài chờ duyệt cho Quản trị
        self._posts = PostStore(self._facebook)  # Quản lý bài đăng (lưu + đăng lại)
        # bài lên lịch (app tự đăng) — đăng đúng giờ khi app đang mở; xử lý xong báo giao diện tải lại danh sách
        self._post_scheduler = PostScheduler(self._posts, on_change=lambda: self._emit("posts_changed", {})).start()
        # nghe nhóm Zalo (Cài đặt chung → Zalo) — bật sẵn nếu lần trước đang bật; tắt app thì dừng tiến trình Node
        from ..zalo_listener import ZaloListener

        self._zalo = ZaloListener(settings, self._emit, lambda: self._adreq())
        if settings.get("zalo_listen"):
            self._zalo.start()
        atexit.register(self._zalo.shutdown)
        from ..campaign.pipeline import CampaignRunner
        from ..campaign.ai import migrate_legacy_keys
        migrate_legacy_keys()  # khoá cũ nhập ở Thư viện chiến dịch → Cài đặt
        self._campaigns = CampaignRunner(settings, self._license, self._facebook, self._emit,
                                         images=self._images, videos=self._runner, ads=self._ads)
        from ..cast import CastRunner
        self._cast = CastRunner(settings, self._license, self._emit, images=self._images)  # Nhân vật & Layout
        from ..studio import StudioRunner
        self._studio = StudioRunner(settings, self._license, self._emit, images=self._images, videos=self._runner)
        self._studio.cast = self._cast  # Studio dùng nhân vật / layout cố định
        from ..canvas import CanvasRunner
        self._canvas = CanvasRunner(settings, self._emit, images=self._images, videos=self._runner,
                                    facebook=self._facebook, ads=self._ads, studio=self._studio)  # Canvas
        # chạy quy trình xong → trợ lý Claude tự điều phối (chỉ khi Canvas đó bật): chấm theo tiêu chí, giao khối làm lại
        self._canvas.on_flow_done = lambda bid, rec: self._assist().after_run(bid, rec)
        self._canvas.on_auto_stop = lambda bid: self._assist().stop_auto(bid)  # 📋 dừng tác vụ đang 🤖 chấm
        from ..canvas_schedule import CanvasScheduler  # ⏰ lập lịch chạy Canvas (chạy khi app đang mở)

        self._canvas_scheduler = CanvasScheduler(self._canvas).start()
        # 🎬 Grok Canvas: cùng chức năng Canvas, bảng riêng, model định sẵn ở Cài đặt của màn (sự kiện fcanvas_*)
        self._fcanvas = CanvasRunner(settings, self._emit, images=self._images, videos=self._runner,
                                     facebook=self._facebook, ads=self._ads, studio=self._studio, variant="flow")
        self._fcanvas.on_flow_done = lambda bid, rec: self._fcanvas_assist().after_run(bid, rec)
        self._fcanvas.on_auto_stop = lambda bid: self._fcanvas_assist().stop_auto(bid)
        self._fcanvas_scheduler = CanvasScheduler(self._fcanvas).start()
        from ..workflow.runner import WorkflowRunner
        self._workflows = WorkflowRunner(settings, self._license, self._emit, facebook=self._facebook, ads=self._ads,
                                         studio=self._studio)
    def attach(self, window) -> None:
        self._window = window
        self._win_max = False
        self._license.start_heartbeat()

    # ------------------------------------------------------------------ cửa sổ không viền (header = thanh tiêu đề)
    def win_info(self) -> dict:
        w = self._window
        min_w, min_h = getattr(w, "min_size", (1200, 760)) if w else (1200, 760)
        return {"frameless": bool(w is not None and getattr(w, "frameless", False)),
                "maximized": getattr(self, "_win_max", False), "min_w": min_w, "min_h": min_h}

    def win_minimize(self) -> None:
        self._window.minimize()

    def win_close(self) -> None:
        self._window.destroy()

    # ------------------------------------------------------------------ ⟳ khởi động lại ứng dụng
    def app_busy(self) -> dict:
        """Việc đang chạy sẽ bị dừng nếu khởi động lại (tác vụ, Trợ lý TVC, Claude đang chờ duyệt qua MCP)."""
        items = []
        try:
            prog = self.system_progress()
            items += [f"{i.get('label')}: {i.get('title') or i.get('id')}" for i in prog.get("active") or []
                      if i.get("status") == "running" and i.get("source") != "post"]
            queued = sum(1 for i in prog.get("active") or [] if i.get("status") == "queued" and i.get("source") != "post")
            if queued:
                items.append(f"{queued} việc đang xếp hàng")
        except Exception:  # noqa: BLE001 — chỉ để cảnh báo, không chặn khởi động lại
            pass
        for sp, agent in (getattr(self, "_tvc_agents", None) or {}).items():  # 👥 phiên TVC của mọi không gian
            if getattr(agent, "_running", False):
                items.append("Trợ lý TVC: Claude đang làm" + (f" ({sp})" if sp else ""))
        mcps = getattr(self, "_mcp_server_obj", None)
        if mcps is not None and mcps._pending:
            items.append(f"Claude (MCP) đang chờ bạn duyệt {len(mcps._pending)} thao tác")
        return {"ok": True, "items": items[:12], "count": len(items)}

    def app_refresh(self) -> dict:
        """⟳ Làm mới (không dừng việc đang chạy): đọc lại settings.json, nạp lại PATH (công cụ vừa cài), xoá bộ nhớ tạm
        trạng thái CLI / Python, áp dụng lại cổng MCP nếu cấu hình đổi, kiểm tra lại công cụ. Giao diện tự tải lại sau đó."""
        import os

        from ..config import settings
        from ..llm import cli_chat, cli_install

        notes = []
        changed = settings.reload()
        if changed:
            notes.append(f"cài đặt: {len(changed)} mục đổi")
        # so với PATH của LẦN LÀM MỚI TRƯỚC (luồng kiểm tra công cụ chạy nền cũng nạp lại PATH → chụp ngay trước khi nạp
        # có thể đã "lỡ" thư mục mới); lần đầu: PATH hiện tại
        seen = getattr(self, "_path_seen", None)
        if seen is None:
            seen = set(p.lower() for p in os.environ.get("PATH", "").split(os.pathsep) if p)
        cli_install.refresh_path()
        now_path = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        added = list(dict.fromkeys(p for p in now_path if p.lower() not in seen))  # PATH có thể lặp thư mục
        self._path_seen = set(p.lower() for p in now_path)
        if added:
            notes.append(f"PATH: thêm {len(added)} thư mục")
        with cli_chat._status_lock:
            cli_chat._status_cache.clear()
        cli_install._py_cache.clear()
        mcps = getattr(self, "_mcp_server_obj", None)
        if mcps is not None and {"mcp_server_on", "mcp_server_port"} & set(changed):
            try:
                if mcps.running():
                    mcps.stop()
                mcps.boot()
                notes.append("cổng MCP: áp dụng cấu hình mới")
            except Exception as exc:  # noqa: BLE001
                notes.append(f"cổng MCP lỗi: {str(exc)[:120]}")
        web = getattr(self, "_web_obj", None)
        if web is not None and {"web_access_on", "web_access_port"} & set(changed):
            try:
                if web.running():
                    web.stop()
                web.boot()
                notes.append("giao diện web: áp dụng cấu hình mới")
            except Exception as exc:  # noqa: BLE001
                notes.append(f"giao diện web lỗi: {str(exc)[:120]}")
        try:
            self.setup_check_bg()  # kiểm tra lại công cụ trong nền → số mục còn thiếu ở thanh bên
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "changed": changed[:50], "path_added": added[:20], "notes": notes}

    def app_restart(self) -> dict:
        """Mở bản mới (chờ bản này thoát) rồi đóng bản này như bấm ✕ — giao diện đã hỏi xác nhận."""
        import logging
        import threading

        from ..restart import relaunch_command, spawn
        from ..server_mode import HOLD_FLAG, mark

        mark(HOLD_FLAG)  # 🖥 watchdog máy chủ: đang khởi động lại → không tự mở thêm bản thứ hai
        try:
            spawn(relaunch_command())
        except OSError as exc:
            return {"ok": False, "error": f"Không mở được bản mới: {exc}"}
        logging.getLogger("app").info("Khởi động lại ứng dụng")
        threading.Timer(0.4, self.win_close).start()  # trả lời giao diện trước rồi mới đóng cửa sổ
        return {"ok": True}

    def win_toggle_maximize(self) -> dict:
        self._win_max = getattr(self, "_win_max", False)
        if self._win_max:
            self._window.restore()
        else:
            self._maximize()
        self._win_max = not self._win_max
        return {"maximized": self._win_max}

    def _maximize(self) -> None:
        """Phóng to vừa vùng làm việc của màn hình (form không viền mặc định phóng to đè cả thanh taskbar)."""
        form = getattr(self._window, "native", None)
        try:
            from System import Func, Type
            from System.Drawing import Rectangle
            from System.Windows.Forms import FormWindowState, Screen

            def apply():
                screen = Screen.FromHandle(form.Handle)
                work, full = screen.WorkingArea, screen.Bounds
                form.MaximizedBounds = Rectangle(work.X - full.X, work.Y - full.Y, work.Width, work.Height)
                form.WindowState = FormWindowState.Maximized

            form.Invoke(Func[Type](apply))
        except Exception:  # không phải WinForms (macOS / Linux) → cách mặc định của pywebview
            self._window.maximize()

    def win_set_bounds(self, x: float, y: float, width: float, height: float) -> None:
        """Kéo giãn cửa sổ từ mép / góc (toạ độ CSS px) — 1 lệnh SetWindowPos để không giật."""
        w = self._window
        min_w, min_h = getattr(w, "min_size", (1200, 760))
        width, height = max(min_w, float(width)), max(min_h, float(height))
        form = getattr(w, "native", None)
        try:
            from ctypes import windll

            scale = form._scale
            windll.user32.SetWindowPos(form.Handle.ToInt32(), None, int(x * scale), int(y * scale),
                                       int(width * scale), int(height * scale), 0x0004 | 0x0010)  # NOZORDER|NOACTIVATE
        except Exception:
            w.resize(int(width), int(height))
            w.move(int(x), int(y))

    def _emit_all(self, event: str, data) -> None:
        """Sự kiện hệ thống gửi MỌI cửa sổ / trình duyệt (không thuộc không gian nào) — chỉ dùng cho dữ liệu không riêng tư."""
        web = getattr(self, "_web_obj", None)
        if web is not None:
            try:
                web.broadcast(event, data, None)
            except Exception:  # noqa: BLE001
                log.debug("web broadcast %s thất bại", event, exc_info=True)
        if self._window is not None:
            try:
                self._window.evaluate_js(f"window.__onBackend && window.__onBackend({json.dumps({'event': event, 'data': data})})")
            except Exception:  # noqa: BLE001
                log.debug("emit %s thất bại", event, exc_info=True)

    def _emit(self, event: str, data) -> None:
        from .. import users

        sp = users.event_space()  # 👥 sự kiện thuộc không gian nào (None = hệ thống → mọi người)
        web = getattr(self, "_web_obj", None)  # 🌐 trình duyệt đang mở Giao diện Web nhận cùng sự kiện
        if web is not None:
            try:
                web.broadcast(event, data, sp)
            except Exception:  # noqa: BLE001
                log.debug("web broadcast %s thất bại", event, exc_info=True)
        if self._window is None or (sp is not None and sp != users._host["view"]):
            return  # cửa sổ app chỉ nhận sự kiện của không gian đang xem
        payload = json.dumps({"event": event, "data": data}, ensure_ascii=False)
        try:
            self._window.evaluate_js(f"window.__onBackend && window.__onBackend({payload})")
        except Exception:  # cửa sổ đang đóng / chưa sẵn sàng
            log.debug("emit %s thất bại", event, exc_info=True)

    # ------------------------------------------------------------------ khởi tạo & cài đặt
    @staticmethod
    def _settings_for_space() -> dict:
        """Cài đặt chung + form đang soạn của không gian đang dùng (tài khoản không thấy form của Máy chủ / người khác)."""
        from .. import users

        data = settings.all()
        if users.space():
            for k in users.PREF_KEYS:
                data.pop(k, None)
            data.update(users.prefs_get())
        return data

    def bootstrap(self) -> dict:
        return {
            "version": __version__,
            "settings": api_mode.settings_view(self._settings_for_space()),
            "categories": registry.categories(),
            "template_count": len(registry.listed()),
            "video_engines": api_mode.engines(ENGINES),  # 🔑 chỉ dùng model trình duyệt → ẩn model API
            "image_engines": api_mode.engines(IMAGE_ENGINES),
            "default_image_engine": api_mode.pick(DEFAULT_IMAGE_ENGINE, IMAGE_ENGINES),
            "image_templates": [t.as_dict() for t in registry.image_templates()],
            "image_running": self._images.running,
            "tasks": self._runner.pool.list(),
            "image_tasks": self._images.pool.list(),
            "profiles": browser_profiles.list_profiles(),
            "profile_sites": browser_profiles.SITE_NAMES,
            "genres": GENRES,
            "voices": VOICES,
            "rates": RATES,
            "aspects": list(ASPECTS),
            "license": self._license.status(),
            "running": self._runner.running,
        }

    # ------------------------------------------------------------------ khoá màn Cài đặt (mật khẩu quản trị)
    def _admin_lock(self):
        if not hasattr(self, "_admin"):
            from ..admin_lock import AdminLock
            self._admin = AdminLock()
        return self._admin

    def settings_lock_state(self) -> dict:
        lock = self._admin_lock()
        lock.touch()  # mở / quay lại màn Cài đặt = còn thao tác → gia hạn mở khoá
        return _ok(lock=lock.state())

    def settings_unlock(self, password: str) -> dict:
        from ..admin_lock import LockError
        try:
            return _ok(lock=self._admin_lock().unlock(password))
        except LockError as exc:
            return _fail(exc)

    def settings_set_password(self, new: str, old: str = "") -> dict:
        from ..admin_lock import LockError
        try:
            return _ok(lock=self._admin_lock().set_password(new, old))
        except LockError as exc:
            return _fail(exc)

    def settings_lock(self) -> dict:
        return _ok(lock=self._admin_lock().lock())

    def save_settings(self, values: dict) -> dict:
        from .. import users

        if users.space() and users.is_pref_save([values]):  # 👥 form đang soạn của tài khoản → lưu riêng không gian đó
            users.prefs_set(values)
            return {**settings.all(), **users.prefs_get()}
        lock = self._admin_lock()
        values = lock.guard(values)  # Cài đặt đang khoá → không đổi khoá API / license / menu
        lock.touch()
        before = (settings.get("browser_engine"), settings.get("browser_keepalive"))
        result = settings.update(values)
        if before != (settings.get("browser_engine"), settings.get("browser_keepalive")):
            from ..llm import chrome_pool  # đổi cách điều khiển Chrome → đóng Chrome mở sẵn đang rảnh
            chrome_pool.stop_idle()
        return result

    def pick_output_dir(self) -> dict:
        folder_dialog = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        result = self._window.create_file_dialog(folder_dialog, directory=str(settings.output_dir))
        if result:
            settings.update({"output_dir": result[0] if isinstance(result, (list, tuple)) else result})
        return settings.all()

    def pick_music_dir(self) -> dict:
        folder_dialog = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        result = self._window.create_file_dialog(folder_dialog)
        if result:
            settings.update({"music_dir": result[0] if isinstance(result, (list, tuple)) else result})
        return settings.all()

    def pick_files(self, kind: str) -> list:
        """kind = 'layout' (1 ảnh hoặc HTML) | 'products' (nhiều ảnh)… (🌐 Giao diện Web: tải tệp lên thay hộp chọn)."""
        file_types = PICK_TYPES.get(kind)
        if file_types is None:
            return []
        from .. import osutil

        if osutil.in_web():  # 🌐 không mở hộp chọn tệp trên máy chủ: trình duyệt chọn + tải lên rồi gọi lại lệnh
            files = osutil.picked_files(kind)
            return files if kind in PICK_MULTI else files[:1]
        open_dialog = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        result = self._window.create_file_dialog(open_dialog, allow_multiple=kind in PICK_MULTI, file_types=file_types)
        return list(result or [])

    def open_output_dir(self) -> dict:
        open_path(settings.output_dir)
        return _ok()

    def open_url(self, url: str, compact: bool = False) -> dict:
        """Mở link ngoài thành cửa sổ popup gọn (~70% màn hình, căn giữa) bằng Chrome của người dùng (--app: không thanh
        tab / địa chỉ, giữ đăng nhập Facebook…). compact = cửa sổ dọc nhỏ sát mép phải (xem bài / Reels vừa đăng).
        Không có Chrome → trình duyệt mặc định như cũ."""
        import subprocess
        import webbrowser

        url = str(url or "")
        if not url.startswith("https://"):
            return _ok()
        try:
            from ..llm.chrome_pool import _chrome_exe

            exe = _chrome_exe("chrome")
        except RuntimeError:
            webbrowser.open(url)
            return _ok()
        x, y, w, h = _popup_rect(compact)
        subprocess.Popen([exe, f"--app={url}", f"--window-size={w},{h}", f"--window-position={x},{y}"])
        return _ok()

    def offer_answer(self, rid: str, choice: str, text: str = "", always: bool = False) -> dict:
        """Form duyệt đề xuất của model: choice = agree | custom (kèm text) | stop; always = từ giờ tự đồng ý."""
        from ..llm import offers

        if not offers.answer(rid, choice, text, always):
            return _fail("Form duyệt đã hết hạn (đã tự đồng ý) hoặc tác vụ đã dừng")
        return _ok()

    # ------------------------------------------------------------------ đăng nhập
    def browser_login(self, provider: str = "gemini_browser", profile_id: str = "") -> dict:
        """Mở cửa sổ đăng nhập model trong profile chỉ định (rỗng = profile rảnh đầu tiên được gán cho model)."""
        from ..llm.browser_chat import SITES, open_login_window

        site = provider.removesuffix("_browser")
        if site not in SITES:
            return _fail(ValueError(f"Provider '{provider}' không dùng trình duyệt"))
        name = SITES[site].name
        profiles = {p["id"]: p for p in browser_profiles.list_profiles()}
        if profile_id and profile_id not in profiles:
            return _fail(ValueError("Không tìm thấy profile"))
        if profile_id and profiles[profile_id]["busy"]:
            return _fail(ValueError(f"Profile “{profiles[profile_id]['name']}” đang được dùng — chờ tác vụ xong"))
        label = f"{name} · {profiles[profile_id]['name']}" if profile_id else name
        from .. import osutil, remote_view

        view = None
        if osutil.in_web():  # 🌐 cửa sổ đăng nhập mở trên MÁY CHỦ → xem & điều khiển ngay trên web (🖥 Màn hình từ xa)
            from .. import users

            view = remote_view.pending(f"Đăng nhập {label}", (users.current() or {}).get("username", ""), "login")

        def run():
            if view is None:
                self._emit("toast", {"message": f"Đăng nhập {label} trong cửa sổ trình duyệt, xong thì đóng cửa sổ đó."})
            self._emit("profiles", {"profiles": browser_profiles.list_profiles()})
            try:
                with browser_profiles.task_context(profile_id):
                    open_login_window(site, settings.get("browser_channel"),
                                      on_open=(lambda folder: remote_view.start(view, folder)) if view else None)
                self._emit("toast", {"message": f"Đã lưu phiên đăng nhập {label}", "level": "ok"})
            except Exception as exc:  # lỗi mở trình duyệt hiển thị cho người dùng
                self._emit("toast", {"message": f"Không mở được trình duyệt: {exc}", "level": "error"})
                if view is not None:
                    view.fail(f"Không mở được trình duyệt: {exc}")
            finally:
                if view is not None:
                    view.close()  # cửa sổ đăng nhập đã đóng → ngắt màn hình từ xa
                self._emit("profiles", {"profiles": browser_profiles.list_profiles()})

        threading.Thread(target=run, daemon=True).start()
        return _ok(rview=view.id) if view is not None else _ok()

    # ---- 🖥 Màn hình từ xa (Giao diện Web, chỉ Quản trị): xem & điều khiển Chrome của máy chủ — app/remote_view.py
    def _rview(self, vid: str):
        from .. import remote_view, users

        v = remote_view.get(vid)
        me = (users.current() or {}).get("username", "")
        if v.owner and me and v.owner != me:
            raise remote_view.RemoteViewError("Màn hình này của người khác")
        return v

    def rview_frame(self, vid: str, since: int = 0) -> dict:
        try:
            return _ok(view=self._rview(vid).snapshot(int(since or 0)))
        except Exception as exc:  # noqa: BLE001
            return _fail(exc)

    def rview_input(self, vid: str, events: list) -> dict:
        try:
            self._rview(vid).push(events)
            return _ok()
        except Exception as exc:  # noqa: BLE001
            return _fail(exc)

    def rview_close(self, vid: str, done: bool = False) -> dict:
        try:
            self._rview(vid).close(bool(done))
            return _ok()
        except Exception as exc:  # noqa: BLE001
            return _fail(exc)

    def rview_list(self) -> dict:
        """Chrome của profile đang mở trên máy chủ (để xem — VD trang đòi xác minh giữa tác vụ)."""
        from .. import remote_view

        return _ok(chromes=remote_view.running_chromes())

    def rview_open(self, profile_id: str) -> dict:
        from .. import remote_view, users

        profiles = {p["id"]: p for p in browser_profiles.list_profiles()}
        if profile_id not in profiles:
            return _fail(ValueError("Không tìm thấy profile"))
        folder = browser_profiles.profile_dir(profile_id)
        if not remote_view.port_of(folder):
            return _fail(ValueError("Chrome của profile này không đang mở (hoặc mở kiểu cũ không cho xem từ xa)"))
        v = remote_view.open_view(folder, f"Chrome · {profiles[profile_id].get('name') or profile_id}",
                                  (users.current() or {}).get("username", ""), "live", wait_s=10)
        return _ok(rview=v.id)

    def license_login(self) -> dict:
        from .. import osutil

        if osutil.in_web() and not self._license.dev_mode:  # 🌐 mở trang đăng nhập ở trình duyệt người dùng, máy chủ chờ
            url, state = self._license.login_url()

            def wait():
                try:
                    lic = self._license.wait_login(state)
                    self._emit("license", lic)
                    self._emit("toast", {"message": "Đăng nhập ITNNV thành công", "level": "ok"})
                except LicenseError as exc:
                    self._emit("toast", {"message": str(exc), "level": "error"})

            threading.Thread(target=wait, daemon=True, name="license-login").start()
            return _ok(open=url, pending=True, license=self._license.status())
        try:
            return _ok(license=self._license.login())
        except LicenseError as exc:
            return _fail(exc)

    def license_logout(self) -> dict:
        return _ok(license=self._license.logout())

    def license_refresh(self) -> dict:
        return _ok(license=self._license.verify())
