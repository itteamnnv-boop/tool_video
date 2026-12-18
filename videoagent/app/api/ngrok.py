"""API · 🌍 Truy cập từ Internet (ngrok_*) — app/ngrok_tunnel.py. Chỉ cửa sổ app trên máy chủ (web gọi vào bị chặn:
tắt ngrok từ chính kết nối qua ngrok sẽ tự cắt mình). Authtoken không bao giờ trả về giao diện. Sự kiện: ngrok_changed."""
import atexit

from .common import _fail, _ok


class NgrokApi:
    def _ngrok(self):
        obj = getattr(self, "_ngrok_obj", None)
        if obj is None:
            from ..config import settings
            from ..ngrok_tunnel import NgrokTunnel

            def web_port() -> int:
                web = getattr(self, "_web_obj", None)
                return web.port() if web is not None and web.running() else 0

            obj = self._ngrok_obj = NgrokTunnel(settings, web_port, self._emit)
            atexit.register(lambda: obj.stop(user=False))
        return obj

    def _ngrok_call(self, fn, *args) -> dict:
        from ..ngrok_tunnel import NgrokError

        try:
            fn(*args)
        except NgrokError as exc:
            return _fail(exc)
        return _ok(state=self._ngrok().state())

    def ngrok_state(self) -> dict:
        return _ok(state=self._ngrok().state())

    def ngrok_boot(self) -> dict:
        """Mở app: tự bật ngrok nếu đã chọn "tự mở khi mở app" (Giao diện Web phải đang bật)."""
        n = self._ngrok()
        n.boot()
        return _ok(state=n.state())

    def ngrok_set(self, on: bool) -> dict:
        n = self._ngrok()
        if on:
            def start():
                n.start()
                n.wait_url(20)  # chờ ngrok báo đường dẫn công khai (hoặc lỗi) để giao diện hiện ngay
            return self._ngrok_call(start)
        return self._ngrok_call(n.stop)

    def ngrok_save(self, domain=None, auto=None) -> dict:
        return self._ngrok_call(self._ngrok().save, domain, auto)

    def ngrok_token(self, token: str) -> dict:
        """Lưu authtoken (giao diện chỉ gửi lên, không bao giờ nhận lại)."""
        return self._ngrok_call(self._ngrok().set_token, str(token or ""))

    def ngrok_clear_token(self) -> dict:
        return self._ngrok_call(self._ngrok().clear_token)
