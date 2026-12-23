"""VideoAgent — tạo video ngắn bằng AI. Chạy: python main.py"""
import logging
import os
import sys

# Windows mặc định ghi chữ bằng cp1252 (console, file mở không ghi encoding, tiến trình con…) → tiếng Việt báo lỗi
# "'charmap' codec can't encode". Bản exe chạy ở chế độ UTF-8 (build.ps1: --python-option "X utf8"); khi chạy từ mã
# nguồn thì ép console sang UTF-8, và tiến trình con (python phụ, node…) kế thừa UTF-8.
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):  # exe dạng cửa sổ: không có console (None)
        pass

import webview

from app.api import Api
from app.paths import LOG_FILE
from app.server import start_server


def _boot_server(api, settings) -> None:
    """🖥 Chế độ Máy chủ: bật Giao diện Web + ngrok ngay (không đợi cửa sổ tải xong), kiểm tra profile định kỳ."""
    import threading

    from app import server_mode

    def run():
        if not settings.get("web_access_on"):  # máy chủ: Web luôn bật (cần mật khẩu web — đặt 1 lần trong cửa sổ app)
            res = api.web_access_set(on=True) or {}
            if res.get("ok") is False:
                logging.getLogger("app").warning("Chưa bật được Giao diện Web: %s", res.get("error"))
        for name in ("web_access_boot", "ngrok_boot"):
            try:
                getattr(api, name)()
            except Exception:  # noqa: BLE001
                logging.getLogger("app").exception("%s lỗi", name)

    threading.Thread(target=run, name="srv-boot", daemon=True).start()
    server_mode.start_checker(settings, api._emit)


class _MaskSecrets(logging.Filter):
    """🔒 Che giá trị bí mật trong URL ở nhật ký (vd httpx ghi “GET https://…/mcp?key=…”)."""
    RE = None

    def filter(self, record):
        import re
        if _MaskSecrets.RE is None:
            _MaskSecrets.RE = re.compile(r"([?&](?:key|api_?key|token|access_token|secret|sig|signature|password)=)[^&\s\"'<>]+",
                                         re.I)
        try:
            msg = record.getMessage()
        except Exception:
            return True
        masked = _MaskSecrets.RE.sub(r"\1•••", msg)
        if masked != msg:
            record.msg, record.args = masked, None
        return True


def main() -> None:
    handlers = [logging.FileHandler(LOG_FILE, encoding="utf-8"), logging.StreamHandler()]
    for h in handlers:
        h.addFilter(_MaskSecrets())
    logging.basicConfig(
        level=logging.DEBUG if os.environ.get("VIDEOAGENT_DEBUG") == "1" else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )
    logging.getLogger("app").info("Khởi động VideoAgent · Python UTF-8 mode=%s · stdout=%s",
                                  sys.flags.utf8_mode, getattr(sys.stdout, "encoding", None))
    from app import server_mode
    from app.config import settings

    server_mode.setup_claude_home()  # 🖥 Claude CLI của app: cấu hình riêng, không nạp extension / plugin của Windows
    server_mode.on_boot()
    url = start_server()
    api = Api()
    if server_mode.enabled(settings):
        _boot_server(api, settings)
    # cửa sổ không viền: thanh tiêu đề Windows gộp vào header của app (nút thu nhỏ / phóng to / đóng vẽ trong UI).
    # VIDEOAGENT_NATIVE_FRAME=1 → dùng lại khung cửa sổ Windows như cũ. macOS / Linux: luôn dùng thanh tiêu đề gốc
    # (3 nút đèn của macOS) — giao diện tự ẩn nút thu nhỏ / phóng to / đóng vẽ trong app.
    frameless = sys.platform == "win32" and os.environ.get("VIDEOAGENT_NATIVE_FRAME") != "1"
    window = webview.create_window(
        "Video Agent Tool", url=url, js_api=api, width=1600, height=980,
        min_size=(1200, 760), background_color="#0b0f0c", frameless=frameless, easy_drag=False,
        minimized="--server" in sys.argv,  # 🖥 tự chạy khi đăng nhập Windows: cửa sổ thu nhỏ, người dùng vào qua Web
    )
    api.attach(window)
    # Linux: Qt WebEngine (đóng gói kèm bản .deb); Windows / macOS: pywebview tự chọn (WebView2 / WebKit)
    gui = "qt" if sys.platform.startswith("linux") else None
    webview.start(gui=gui, debug=os.environ.get("VIDEOAGENT_DEBUG") == "1")


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:  # build.ps1: bản build nạp đủ thư viện chưa (ghi kết quả ra file, exe không có console)
        from app.setup_tools import selfcheck

        i = sys.argv.index("--selfcheck")
        sys.exit(selfcheck(sys.argv[i + 1] if len(sys.argv) > i + 1 else ""))
    from app.restart import handle_argv

    sys.argv = handle_argv(sys.argv)  # ⟳ khởi động lại: chờ bản cũ thoát hẳn rồi mới mở cửa sổ
    main()
