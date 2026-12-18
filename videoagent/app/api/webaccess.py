"""API · 🌐 Giao diện Web (web_access_*): mở giao diện app trên trình duyệt trong mạng nội bộ (app/web_access.py).
Chỉ gọi được từ cửa sổ app (web gọi vào bị chặn). Sự kiện: web_access_changed. Mật khẩu / mã phiên không trả về."""
import atexit

from .common import _fail, _ok


class WebAccessApi:
    def _web(self):
        obj = getattr(self, "_web_obj", None)
        if obj is None:
            from ..config import settings
            from ..web_access import WebAccess

            obj = self._web_obj = WebAccess(self, settings)
            atexit.register(obj.stop)
        return obj

    def _web_call(self, fn, *args) -> dict:
        from ..web_access import WebAccessError

        try:
            res = fn(*args)
            out = {"state": self._web().state()}
            if isinstance(res, (int, str)) and not isinstance(res, bool):
                out["result"] = res
            return _ok(**out)
        except (WebAccessError, OSError, ValueError) as exc:
            return _fail(exc)

    def web_access_state(self) -> dict:
        return _ok(state=self._web().state())

    def web_access_boot(self) -> dict:
        """Mở app: bật lại Giao diện Web nếu lần trước đang bật."""
        return self._web_call(self._web().boot)

    def web_access_set(self, on=None, port=None) -> dict:
        res = self._web_call(self._web().set, on, port)
        ng = getattr(self, "_ngrok_obj", None)  # 🌍 tắt Giao diện Web → tắt luôn ngrok (không còn gì để mở ra Internet)
        if ng is not None and ng.running() and not self._web().running():
            ng.stop()
        return res

    def web_access_password(self, new: str) -> dict:
        """Đặt / đổi mật khẩu web (đăng xuất mọi thiết bị)."""
        return self._web_call(self._web().set_password, str(new or ""))

    def web_access_logout(self, sid: str = "") -> dict:
        """Đăng xuất 1 thiết bị (sid) hoặc tất cả (sid rỗng)."""
        return self._web_call(self._web().logout_id, str(sid or ""))

    def web_access_clear_log(self) -> dict:
        return self._web_call(self._web().clear_log)
