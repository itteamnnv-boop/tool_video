"""API · 👥 Người dùng (users_*): tài khoản đăng nhập Giao diện Web, vai trò, màn được dùng, giới hạn (app/users.py).
Chỉ gọi được từ cửa sổ app (web gọi vào bị chặn). Khoá / đổi mật khẩu / xoá → đăng xuất người đó ở mọi thiết bị
(đổi vai trò / màn: áp dụng ngay ở lệnh kế tiếp). Sự kiện: users_changed. Mật khẩu không bao giờ trả về giao diện."""
from .common import _fail, _ok


class UsersApi:
    def _users_call(self, fn, *args, kick: str = "") -> dict:
        from ..users import UserError, store

        try:
            res = fn(*args)
        except (UserError, OSError, ValueError) as exc:
            return _fail(exc)
        if kick:
            web = getattr(self, "_web_obj", None)
            if web is not None:
                web.logout_user(kick)
        self._emit("users_changed", {})
        out = {"users": store().list(), "groups": store().groups_list()}
        if isinstance(res, dict):
            out["user"] = res
        return _ok(**out)

    def users_meta(self) -> dict:
        """Vai trò, danh sách màn giao được, giới hạn mặc định."""
        from ..users import ACTIONS, DEFAULT_LIMITS, ROLES, SCREENS, applicable, norm_perms

        return _ok(roles={k: {"label": v["label"], "hint": v["hint"], "screens": v["screens"], "spend": v["spend"],
                              "publish": v["publish"], "write": v["write"], "admin": v["admin"],
                              "perms": norm_perms(None, k)} for k, v in ROLES.items()},
                   screens=SCREENS, limits=DEFAULT_LIMITS, actions=ACTIONS, applicable=applicable())

    def users_list(self) -> dict:
        from ..users import store

        sessions = {}
        web = getattr(self, "_web_obj", None)
        if web is not None:
            for s in web.state()["sessions"]:
                sessions[s.get("user", "")] = sessions.get(s.get("user", ""), 0) + 1
        from .. import spaces
        from ..config import settings

        try:
            used = spaces.usage(settings)  # 🗂 dung lượng thư mục video của từng không gian
        except OSError:
            used = {}
        return _ok(users=store().list(), groups=store().groups_list(), sessions=sessions, usage=used,
                   pages=self._fb_pages())

    def _fb_pages(self) -> list:
        """📣 Mọi Fanpage đã tải ở Cài đặt → Facebook (id, name, picture, connected) — để phân page (không có token)."""
        fb = getattr(self, "_facebook", None)
        return fb.all_pages() if fb is not None else []

    def users_page_access(self, page_id: str, users: list, groups: list) -> dict:
        """📣 Phân theo page: người / nhóm trong danh sách được dùng page_id, còn lại bỏ page này."""
        from ..users import store

        all_ids = [p["id"] for p in self._fb_pages()]
        return self._users_call(store().set_page_access, str(page_id or ""), list(users or []), list(groups or []),
                                all_ids)

    def users_group_save(self, group_id: str, data: dict) -> dict:
        """👥 Tạo (group_id rỗng) / sửa nhóm: name, role, screens (None = theo vai trò), limits — áp ngay cho thành viên."""
        from ..users import store

        return self._users_call(store().save_group, str(group_id or ""), dict(data or {}))

    def users_group_delete(self, group_id: str) -> dict:
        """Xoá nhóm → thành viên quay về quyền riêng của họ."""
        from ..users import store

        return self._users_call(store().delete_group, str(group_id or ""))

    def users_create(self, username: str, data: dict) -> dict:
        from ..users import store

        return self._users_call(store().save, str(username or ""), dict(data or {}), True)

    def users_update(self, username: str, data: dict) -> dict:
        from ..users import store

        data = {k: v for k, v in dict(data or {}).items() if k != "password"}
        kick = str(username or "").strip().lower() if data.get("disabled") else ""
        return self._users_call(store().save, str(username or ""), data, kick=kick)

    def users_password(self, username: str, password: str) -> dict:
        from ..users import store

        name = str(username or "").strip().lower()
        return self._users_call(store().set_password, name, str(password or ""), kick=name)

    def users_delete(self, username: str) -> dict:
        from ..users import store

        name = str(username or "").strip().lower()
        res = self._users_call(store().delete, name, kick=name)
        fb = getattr(self, "_facebook", None)
        if res.get("ok") and fb is not None:  # 📣 bỏ Facebook + page chỉ người này tự kết nối
            fb.member_logout(name)
        return res
