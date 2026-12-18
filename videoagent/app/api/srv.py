"""API · 🖥 Máy chủ (app/server_mode.py).
srv_*      — Quản trị xem trên Web: tình trạng máy chủ, kiểm tra đăng nhập profile (chỉ mở trang, không tốn lượt).
srvsetup_* — chỉ trong cửa sổ app trên máy chủ (web gọi bị chặn): tự chạy khi đăng nhập Windows, không ngủ, tệp thoát
             Remote Desktop giữ phiên, tắt máy chủ. Không trả token / mật khẩu. Sự kiện: srv_status, srv_alert."""
import threading
import time

from .common import _fail, _ok

STARTED = time.time()


class SrvApi:
    def _srv_settings(self):
        from ..config import settings

        return settings

    def srv_status(self) -> dict:
        from .. import __version__, remote_view, server_mode as sm

        st = self._srv_settings()
        web = getattr(self, "_web_obj", None)
        ws = web.state() if web is not None else {}
        ng = getattr(self, "_ngrok_obj", None)
        ngs = ng.state() if ng is not None else {}
        try:
            prog = self.system_progress() or {}
        except Exception:  # noqa: BLE001
            prog = {}
        try:
            chromes = remote_view.running_chromes()
        except Exception:  # noqa: BLE001
            chromes = []
        return _ok(status={
            "version": __version__, "uptime_s": int(time.time() - STARTED), "server_mode": sm.enabled(st),
            "web": {"running": bool(ws.get("running")), "urls": web.urls() if web is not None and ws.get("running") else [],
                    "sessions": len(ws.get("sessions") or [])},
            "ngrok": {"running": bool(ngs.get("running")), "url": ngs.get("url") or ""},
            "disks": sm.disks([sm.DATA_DIR, st.get("output_dir"), st.get("tvc_root"), st.get("music_dir")]),
            "tasks": {"running": int(prog.get("running") or 0), "queued": int(prog.get("queued") or 0)},
            "chromes": chromes,
            "claude": {"logged_in": sm.claude_logged_in(), "isolated": sm.claude_dir() == sm.CLAUDE_HOME},
            "profiles": sm.profiles_status(), "check_min": int(st.get("srv_check_min") or 0),
            "autostart": sm.autostart_on(),
        })

    def srv_check(self, profile_id: str = "") -> dict:
        """Kiểm tra đăng nhập (nền) — kết quả về qua sự kiện srv_status / srv_alert."""
        from .. import server_mode as sm

        if sm._running.locked():
            return _fail("Đang kiểm tra — chờ lượt trước xong")
        threading.Thread(target=sm.check_profiles, kwargs={"only": str(profile_id or ""), "emit": self._emit},
                         name="srv-check", daemon=True).start()
        return _ok(started=True)

    # ---------------------------------------------------------------- chỉ cửa sổ app trên máy chủ
    def srvsetup_state(self) -> dict:
        from .. import server_mode as sm

        st = self._srv_settings()
        return _ok(state={"server_mode": sm.enabled(st), "autostart": sm.autostart_on(), "exe": bool(sm.app_exe()),
                          "check_min": int(st.get("srv_check_min") or 0),
                          "claude_logged_in": sm.claude_logged_in(), "claude_dir": str(sm.claude_dir())})

    def srvsetup_autostart(self, on: bool) -> dict:
        from .. import server_mode as sm

        try:
            sm.set_autostart(bool(on))
        except (sm.ServerError, OSError) as exc:
            return _fail(str(exc))
        return self.srvsetup_state()

    def srvsetup_power(self) -> dict:
        from .. import server_mode as sm

        return _ok(lines=sm.power_never_sleep())

    def srvsetup_rdp_bat(self) -> dict:
        from .. import server_mode as sm

        try:
            return _ok(path=str(sm.write_rdp_bat()))
        except OSError as exc:
            return _fail(str(exc))

    def srvsetup_shutdown(self) -> dict:
        """Tắt hẳn máy chủ (giao diện đã hỏi xác nhận): watchdog không mở lại cho tới lần đăng nhập Windows sau."""
        from .. import server_mode as sm

        sm.mark(sm.STOP_FLAG)
        threading.Timer(0.4, self.win_close).start()
        return _ok()
