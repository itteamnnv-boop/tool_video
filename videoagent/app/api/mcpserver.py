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

    def mcp_server_set(self, on=None, port=None, groups=None, full=None) -> dict:
        """Bật / tắt cổng, đổi cổng, chọn nhóm công cụ được mở, ⚡ Toàn quyền (nhóm tốn lượt không hỏi)."""
        return self._mcps_call(self._mcps().set, on, port, groups, full)

    def mcp_server_approve(self, rid: str, allow: bool, grant: bool = False) -> dict:
        """Người dùng duyệt / từ chối 1 thao tác Claude yêu cầu (grant = cho phép nhóm tốn lượt trong 1 giờ)."""
        return self._mcps_call(self._mcps().approve, str(rid or ""), bool(allow), bool(grant))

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
