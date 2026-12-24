"""API · 🔌 VideoAgent MCP (mcp_server_*): cổng MCP cho Claude Code / Codex điều khiển app (app/mcp_server.py).
Sự kiện lên giao diện: mcp_server_approval (hộp xin duyệt), mcp_server_changed (nhật ký / trạng thái).
Mã bí mật không bao giờ trả về giao diện (lệnh hiển thị đã che)."""
import atexit

from .common import _fail, _ok


class McpServerApi:
    def _mcps(self):
        obj = getattr(self, "_mcp_server_obj", None)
        if obj is None:
            from ..config import settings
            from ..mcp_server import AppMcpServer

            obj = self._mcp_server_obj = AppMcpServer(self, settings, self._emit)
            atexit.register(obj.stop)
        return obj

    def _mcps_call(self, fn, *args) -> dict:
        from ..mcp_server import McpServerError

        try:
            res = fn(*args)
            out = {"state": self._mcps().state()}
            if isinstance(res, dict) and "running" not in res:
                out["result"] = res
            return _ok(**out)
        except (McpServerError, OSError, ValueError, RuntimeError) as exc:
            return _fail(exc)

    def mcp_server_state(self) -> dict:
        return _ok(state=self._mcps().state())

    def mcp_server_boot(self) -> dict:
        """Mở app: bật lại cổng MCP nếu lần trước đang bật."""
        return self._mcps_call(self._mcps().boot)

    def mcp_server_set(self, on=None, port=None, groups=None, full=None, remote=None, self_publish=None) -> dict:
        """Bật / tắt cổng, đổi cổng, chọn nhóm công cụ được mở, ⚡ Toàn quyền (nhóm tốn lượt không hỏi),
        🌍 cho Claude ở máy khác nối qua ngrok, 📣 Claude / Codex tự xác nhận đăng bài (không hỏi trên app)."""
        return self._mcps_call(self._mcps().set, on, port, groups, full, remote, self_publish)

    def mcp_server_reveal_token(self, password: str = "") -> dict:
        """🔑 Quản trị (Giao diện Web) lấy lệnh kết nối CÓ mã bí mật để dán vào Claude Code trên máy mình — phải nhập lại
        mật khẩu; sai 5 lần → khoá 5 phút. Lời gọi được ghi Nhật ký thao tác (mật khẩu che)."""
        import time

        from .. import users

        u = users.current()
        if not u:
            return _fail("Trong cửa sổ app trên máy chủ: dùng nút 📋 Chép lệnh")
        if not users.perms(u).get("admin"):
            return _fail("Chỉ Quản trị lấy được mã kết nối")
        fails = self.__dict__.setdefault("_mcps_reveal_fails", {})
        name = u["username"]
        cnt, until = fails.get(name, (0, 0.0))
        if until > time.time():
            return _fail(f"Sai mật khẩu quá nhiều lần — thử lại sau {int(until - time.time()) // 60 + 1} phút")
        if users.store().check(name, str(password or "")) is None:
            cnt += 1
            fails[name] = (0, time.time() + 300) if cnt >= 5 else (cnt, 0.0)
            return _fail("Sai mật khẩu" + ("" if cnt >= 5 else f" (còn {5 - cnt} lần thử)"))
        fails.pop(name, None)
        m = self._mcps()
        if not m.running():
            return _fail("Cổng MCP đang tắt — bật cổng trước")
        url = m.remote_url() if m.remote() else ""
        cmd = m.shell(m.command(masked=False, url=url))
        return _ok(command=cmd, url=url or m.url(), remote=bool(url),
                   note="" if url else "Chưa có đường ngrok / chưa bật “Cho nối qua ngrok” — lệnh này chỉ chạy trên máy chủ")

    def mcp_server_approve(self, rid: str, allow: bool, grant: bool = False, always: bool = False) -> dict:
        """Người dùng duyệt / từ chối 1 thao tác Claude yêu cầu (grant = cho phép nhóm tốn lượt trong 1 giờ; always =
        đăng bài: cho phép và từ nay không hỏi lại — bật “Claude / Codex tự xác nhận đăng bài”)."""
        return self._mcps_call(self._mcps().approve, str(rid or ""), bool(allow), bool(grant), always is True)

    def mcp_server_revoke(self) -> dict:
        """Huỷ "Cho phép 1 giờ"."""
        return self._mcps_call(self._mcps().revoke_grant)

    def mcp_server_add_claude(self) -> dict:
        """Thêm VideoAgent vào Claude Code (chạy `claude mcp add` trong app — mã bí mật không qua giao diện)."""
        return self._mcps_call(self._mcps().add_to_claude)

    def mcp_server_add_codex(self) -> dict:
        """Thêm / cập nhật VideoAgent trong config.toml của Codex (mã bí mật không qua giao diện)."""
        return self._mcps_call(self._mcps().add_to_codex)

    def mcp_server_copy(self) -> dict:
        """Chép lệnh kết nối (có mã bí mật) vào clipboard của máy."""
        return self._mcps_call(self._mcps().copy_command)

    def mcp_server_reset_token(self) -> dict:
        return self._mcps_call(self._mcps().reset_token)

    def mcp_server_clear_log(self) -> dict:
        return self._mcps_call(self._mcps().clear_log)

    def mcp_server_logs(self, limit=500, caller="", tool="", only_err=False, query="") -> dict:
        """📜 Nhật ký theo dõi MCP (mới nhất trước) + lời gọi đang chạy; lọc nơi gọi / công cụ / chỉ lỗi / từ khoá."""
        try:
            return _ok(**self._mcps().logs(limit, str(caller or ""), str(tool or ""), bool(only_err), str(query or "")))
        except (OSError, ValueError) as exc:
            return _fail(exc)

    def mcp_server_log_csv(self, caller="", tool="", only_err=False, query="") -> dict:
        """Xuất nhật ký theo dõi MCP ra CSV (theo bộ lọc đang chọn)."""
        try:
            return _ok(**self._mcps().log_csv(str(caller or ""), str(tool or ""), bool(only_err), str(query or "")))
        except (OSError, ValueError) as exc:
            return _fail(exc)
