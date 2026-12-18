"""API · ⬆ Cập nhật trong app (update_*) — app/updater.py. Chỉ Quản trị (cửa sổ app / Quản trị web).
Sự kiện: update_changed (trạng thái), server_restarting (sắp khởi động lại để áp dụng)."""
import threading

from .common import _fail, _ok

CHECK_EVERY = 6 * 3600  # tự kiểm tra mỗi 6 giờ (khi bật)


class UpdateApi:
    def _upd(self):
        obj = getattr(self, "_updater_obj", None)
        if obj is None:
            from ..config import settings
            from ..updater import Updater

            obj = self._updater_obj = Updater(settings, self._emit)
        return obj

    def _upd_call(self, fn, *args) -> dict:
        from ..updater import UpdateError

        try:
            fn(*args)
        except UpdateError as exc:
            return _fail(exc)
        return _ok(state=self._upd().state())

    def update_state(self) -> dict:
        return _ok(state=self._upd().state())

    def update_boot(self) -> dict:
        """Giao diện đã mở: bản vừa cập nhật báo "mở được" (tiến trình canh thôi canh) + báo trả về bản cũ nếu có;
        bật tự kiểm tra định kỳ."""
        from .. import updater

        out = {"updated_from": "", "rolled_back": ""}
        if updater.can_update():
            pending = updater.on_boot()
            if pending:
                out["updated_from"] = pending.get("from", "")
            out["rolled_back"] = updater.rolled_back()
            if not getattr(self, "_update_loop", False):
                self._update_loop = True
                threading.Thread(target=self._update_auto, daemon=True, name="update-auto").start()
        return _ok(**out, state=self._upd().state())

    def _update_auto(self) -> None:
        import time

        from ..config import settings
        from ..updater import UpdateError

        time.sleep(20)  # để app mở xong trước
        while True:
            if settings.get("update_auto_check", True) and self._upd().state()["state"] not in ("downloading", "ready",
                                                                                                "restarting"):
                try:
                    self._upd().check()
                except UpdateError:
                    pass  # mất mạng / chưa có bản phát hành — lần sau thử lại
            time.sleep(CHECK_EVERY)

    def update_check(self) -> dict:
        return self._upd_call(self._upd().check)

    def update_download(self) -> dict:
        """Tải ở nền (theo dõi qua sự kiện update_changed)."""
        from ..updater import UpdateError

        upd = self._upd()
        if upd.state()["state"] == "downloading":
            return _ok(state=upd.state())

        def run():
            try:
                upd.download()
            except UpdateError:
                pass  # lỗi đã ghi vào trạng thái
        threading.Thread(target=run, daemon=True, name="update-download").start()
        return _ok(state=upd.state())

    def update_cancel(self) -> dict:
        self._upd().cancel()
        return _ok(state=self._upd().state())

    def update_apply(self) -> dict:
        """Áp dụng bản đã tải (giao diện đã hỏi xác nhận + liệt kê việc đang chạy): đóng app — tiến trình áp dụng
        (app/updater.py APPLY_PS1) chờ app thoát hẳn, đổi tệp rồi tự mở bản mới."""
        import threading as th

        def close():
            th.Timer(0.6, self._close_for_update).start()  # trả lời giao diện trước rồi mới đóng
        return self._upd_call(self._upd().apply, close)

    def _close_for_update(self) -> None:
        """Đóng cửa sổ; app chưa thoát hẳn sau 8 giây (luồng / dịch vụ còn chạy) → chạy dọn dẹp atexit rồi buộc thoát —
        tiến trình áp dụng cần app cũ thoát để thay tệp đang bị khoá."""
        import atexit
        import os

        from ..server_mode import HOLD_FLAG, mark

        mark(HOLD_FLAG)  # 🖥 watchdog máy chủ: đang thay tệp → chờ, để tiến trình cập nhật tự mở bản mới

        def hard_exit():
            try:
                atexit._run_exitfuncs()
            except Exception:  # noqa: BLE001
                pass
            os._exit(0)

        threading.Timer(8.0, hard_exit).start()  # không phải daemon: vẫn chạy khi luồng chính đã xong
        try:
            self.win_close()
        except Exception:  # noqa: BLE001 — không có cửa sổ (chạy nền) → thoát ngay
            hard_exit()

    def update_settings(self, auto=None, repo=None) -> dict:
        from ..config import settings

        patch = {}
        if auto is not None:
            patch["update_auto_check"] = bool(auto)
        if repo is not None:
            repo = str(repo or "").strip().strip("/")
            if repo and repo.count("/") != 1:
                return _fail(ValueError("Repo dạng <chủ>/<tên>"))
            patch["update_repo"] = repo
        if patch:
            settings.update(patch)
        return _ok(state=self._upd().state())
