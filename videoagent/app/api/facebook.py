"""API · Fanpage Facebook + quản lý bài đăng."""
from ..posts import POST_TYPES, SCHEDULABLE

from .common import _fail, _ok, log

TEXT_CHECK_MSG = ("Xem kỹ chữ trên ảnh / video (tên công ty, tên sản phẩm đúng chính tả) rồi tick “Đã soát chữ trên hình” "
                  "trước khi duyệt / đăng")


class FacebookApi:
    # ------------------------------------------------------------------ fanpage Facebook
    def _fb_call(self, fn, *args) -> dict:
        from ..facebook import FacebookError

        try:
            return _ok(fb=fn(*args))
        except FacebookError as exc:
            return _fail(exc)

    def fb_state(self) -> dict:
        return _ok(fb=self._facebook.state())

    def fb_save_app(self, app_id: str, app_secret: str, graph_version: str = "") -> dict:
        return self._fb_call(self._facebook.save_app, app_id, app_secret, graph_version)

    def fb_connect_token(self, token: str) -> dict:
        return self._fb_call(self._facebook.connect_token, token)

    def fb_logout(self) -> dict:
        return self._fb_call(self._facebook.logout)

    def fb_load_pages(self) -> dict:
        return self._fb_call(self._facebook.load_pages)

    def fb_set_connected(self, page_id: str, connected: bool) -> dict:
        return self._fb_call(self._facebook.set_connected, page_id, connected)

    def fb_post(self, page_id: str, message: str, file_path: str = "") -> dict:
        from ..facebook import FacebookError
        from ..post_review import ReviewRequired

        try:
            res = self._facebook.post(page_id, message, file_path)
        except ReviewRequired:  # 📝 chưa duyệt → lưu Chờ duyệt trong Quản lý bài đăng, Quản trị duyệt mới lên Facebook
            page = next((p.get("name", "") for p in self._facebook.state().get("pages", []) if p["id"] == page_id), "")
            try:
                pend = self._posts.pending_new(source="quick", source_name=page, kind="text" if not file_path else "feed",
                                               caption=message, files=[file_path] if file_path else [], page_id=page_id,
                                               page=page, when="now")
            except Exception as exc:  # noqa: BLE001
                return _fail(exc)
            self._emit("posts_changed", {})
            return _ok(pending=True, post={"page": page, "id": pend["id"], "url": ""})
        except (FacebookError, OSError) as exc:
            return _fail(exc)
        try:  # lưu vào Quản lý bài đăng để sửa / đăng lại; lỗi lưu không ảnh hưởng bài đã đăng
            from ..posts import who

            self._posts.record(source="quick", source_name=res.get("page", ""), kind="text" if not file_path else "feed",
                               caption=message, files=[file_path] if file_path else [], page_id=page_id,
                               page=res.get("page", ""), result=res, by=who())
        except Exception:
            log.exception("Không lưu được bài vào Quản lý bài đăng")
        return _ok(post=res)

    # ------------------------------------------------------------------ 📣 Facebook của tôi (người dùng web tự kết nối)
    def _fbme(self, fn=None, *args) -> dict:
        """Chỉ cho tài khoản web đang đăng nhập; page tự kết nối → tự cấp cho chính người đó. Không bao giờ trả token."""
        from .. import users
        from ..facebook import FacebookError

        u = users.current()
        if u is None:
            return _fail("Cửa sổ app trên máy chủ: kết nối Facebook ở Cài đặt → Facebook · Meta")
        name = u["username"]
        if fn is not None:
            try:
                ids = fn(name, *args)
            except FacebookError as exc:
                return _fail(exc)
            users.store().set_fb_pages(name, ids)
            self._emit("users_changed", {})
        return _ok(me=self._facebook.member_state(name))

    def fbme_state(self) -> dict:
        return self._fbme()

    def fbme_connect(self, token: str) -> dict:
        return self._fbme(self._facebook.member_connect, str(token or ""))

    def fbme_reload(self) -> dict:
        return self._fbme(self._facebook.member_reload)

    def fbme_logout(self) -> dict:
        return self._fbme(self._facebook.member_logout)

    # ------------------------------------------------------------------ quản lý bài đăng (lưu + đăng lại)
    def _post_call(self, key: str, fn, *args) -> dict:
        from ..facebook import FacebookError
        from ..posts import PostError

        try:
            return _ok(**{key: fn(*args)})
        except (PostError, FacebookError, OSError) as exc:
            return _fail(exc)

    def post_list(self) -> dict:
        from .. import post_review

        return _ok(posts=self._posts.list(), types=[{"value": k, "label": v} for k, v in POST_TYPES.items()],
                   schedulable=list(SCHEDULABLE), review={**post_review.config(), "approver": post_review.approver()})

    def post_save(self, data: dict) -> dict:
        """Tạo / sửa bài (nháp hoặc bài đã đăng — sửa rồi đăng lại)."""
        return self._post_call("post", self._posts.save, data or {})

    def post_delete(self, pid: str) -> dict:
        return self._post_call("ok", lambda: self._posts.delete(pid) or True)

    def post_publish(self, pid: str, page_ids: list, confirmed: bool = False, scheduled_at: int | None = None,
                     text_checked: bool = False) -> dict:
        """Đăng (lại) bài — chỉ khi người dùng đã bấm xác nhận (confirmed=True); ghi lại ai xác nhận, lúc nào."""
        bad = self._text_gate(pid, page_ids, text_checked)
        if bad:
            return _fail(bad)
        return self._post_call("result", self._posts.publish, pid, page_ids or [], confirmed is True,
                               int(scheduled_at) if scheduled_at else None)

    def post_schedule(self, pid: str, page_ids: list, at: int, confirmed: bool = False, text_checked: bool = False) -> dict:
        """Lên lịch / đổi lịch app tự đăng (giờ + Fanpage) — chỉ khi người dùng đã xác nhận trên giao diện."""
        bad = self._text_gate(pid, page_ids, text_checked)
        if bad:
            return _fail(bad)
        return self._post_call("post", self._posts.schedule, pid, page_ids or [], at, confirmed is True)

    def post_reject(self, pid: str) -> dict:
        """Từ chối bài chờ duyệt (khối Đăng bài trên Canvas gửi vào) — không đăng gì."""
        return self._post_call("post", self._posts.reject, pid)

    def post_unschedule(self, pid: str) -> dict:
        return self._post_call("post", self._posts.unschedule, pid)

    def post_publish_now(self, pid: str, confirmed: bool = False) -> dict:
        """Đăng ngay bài đang lên lịch / lỡ lịch lên các Fanpage của lịch (người dùng bấm xác nhận)."""
        return self._post_call("result", self._posts.publish_now, pid, confirmed is True)

    # ------------------------------------------------------------------ 🏷 danh mục sản phẩm chung + chèn chữ lên ảnh / video
    def _text_gate(self, pid: str, page_ids, text_checked) -> str:
        """Quản trị tự đăng / lên lịch bài có ảnh / video lên page cần duyệt → phải tick “Đã soát chữ trên hình” (người
        không duyệt được thì bài vào Chờ duyệt — Quản trị soát lúc duyệt)."""
        from .. import audit, post_review
        from ..posts import PostError

        ids = [str(x) for x in page_ids or [] if x]
        if not (post_review.approver() and post_review.any_required(ids) and self._posts.has_media(str(pid))):
            return ""
        if text_checked is not True:
            return TEXT_CHECK_MSG
        try:
            self._posts.text_ok(str(pid), audit.who_label())
        except PostError:
            pass  # bài không còn → publish báo lỗi
        return ""

    def brand_catalog_get(self) -> dict:
        """Danh mục sản phẩm chung (tên công ty, sản phẩm, nhãn AI) — ai cũng đọc được để CHỌN khi chèn chữ."""
        from .. import brand_catalog

        return _ok(catalog={**brand_catalog.public(), "logo_data": brand_catalog.logo_data()})

    def _brand_admin(self, fn, path: str = "") -> dict:
        from .. import audit, brand_catalog, osutil, post_review, web_files
        from ..config import settings

        if not post_review.approver():
            return _fail("Chỉ Quản trị sửa được danh mục sản phẩm")
        try:
            if path and osutil.in_web():  # 🌐 chỉ đọc tệp vừa tải lên (web_uploads) / trong thư mục được phép
                from ..web_access import _uploaded

                if not _uploaded([path]):
                    web_files.check(path, settings, "file")
            return _ok(catalog={**fn(audit.who_label()), "logo_data": brand_catalog.logo_data()})
        except (brand_catalog.CatalogError, web_files.WebFileError, OSError) as exc:
            return _fail(exc)

    def admin_brand_save(self, data: dict) -> dict:
        """Quản trị lưu tên công ty / danh sách sản phẩm / nhãn “Có sử dụng AI” (mặc định bật + chữ nhãn)."""
        from .. import brand_catalog

        return self._brand_admin(lambda by: brand_catalog.save(data if isinstance(data, dict) else {}, by))

    def admin_brand_logo(self, path: str = "") -> dict:
        """Đặt logo công ty (ảnh) — path rỗng = bỏ logo."""
        from .. import brand_catalog

        return self._brand_admin(lambda by: brand_catalog.set_logo(str(path or ""), by), str(path or ""))

    def admin_brand_import(self, path: str, replace: bool = False) -> dict:
        """Nhập sản phẩm từ Excel (.xlsx) / CSV: cột “Tên sản phẩm” + “Dòng phụ”. replace=True thay toàn bộ danh mục."""
        from .. import brand_catalog

        return self._brand_admin(lambda by: brand_catalog.import_file(str(path or ""), by, replace is True),
                                 str(path or ""))

    def post_brand(self, pid: str, opts: dict) -> dict:
        """Chèn tên sản phẩm (CHỌN từ danh mục) / tên công ty / nhãn “Có sử dụng AI” lên mọi ảnh / video của bài."""
        res = self._post_call("post", self._posts.brand, str(pid), opts if isinstance(opts, dict) else {})
        self._emit("posts_changed", {})
        return res

    def post_unbrand(self, pid: str) -> dict:
        """Bỏ chữ đã chèn (trả ảnh / video gốc)."""
        res = self._post_call("post", self._posts.unbrand, str(pid))
        self._emit("posts_changed", {})
        return res

    # ------------------------------------------------------------------ 📝 Quản trị duyệt bài đăng (mọi không gian)
    def _review_guard(self):
        from .. import post_review

        if not post_review.approver():
            return _fail("Chỉ Quản trị duyệt được bài đăng")
        return None

    def admin_post_pending(self) -> dict:
        """Bài Chờ duyệt của Máy chủ + mọi tài khoản (mới nhất trước) + cấu hình duyệt + danh sách Fanpage."""
        from .. import post_review, users

        bad = self._review_guard()
        if bad:
            return bad
        rows = []
        for sp in users.all_spaces():
            with users.as_space(sp):
                rows += [{**p, "space": sp} for p in self._posts.list() if p.get("status") == "pending"]
        rows.sort(key=lambda p: (p.get("review") or {}).get("requested_at") or p.get("updated_at") or "", reverse=True)
        pages = [{"id": p["id"], "name": p["name"], "connected": bool(p.get("connected"))}
                 for p in self._facebook.state().get("pages", [])]
        return _ok(posts=rows, review=post_review.config(), pages=pages, schedulable=list(SCHEDULABLE))

    def admin_post_approve(self, space: str, pid: str, page_ids: list | None = None, when: str = "",
                           at: int | None = None, text_checked: bool = False) -> dict:
        """Duyệt bài Chờ duyệt: đăng ngay / hẹn giờ Facebook / lên lịch app tự đăng — dưới tên Quản trị đang duyệt.
        Bài có ảnh / video: Quản trị phải tick “Đã soát chữ trên hình” (text_checked=True) — V282 · điều kiện 5."""
        from .. import audit, post_review, users

        bad = self._review_guard()
        if bad:
            return bad
        by = audit.who_label()
        with users.as_space(str(space or "")):
            if self._posts.has_media(str(pid)):
                if text_checked is not True:
                    return _fail(TEXT_CHECK_MSG)
                self._post_call("post", self._posts.text_ok, str(pid), by)
        with users.as_space(str(space or "")), post_review.approved_as(by, "approve"):
            res = self._post_call("result", self._posts.approve, str(pid), page_ids or None, str(when or ""),
                                  int(at) if at else None)
        self._emit("posts_changed", {})
        return res

    def _mcp_post_approve(self, pid: str, page_ids=None, when: str = "", at=None, text_checked: bool = False,
                          by: str = "") -> dict:
        """📣 Claude / Codex duyệt & đăng bài Chờ duyệt qua MCP (công cụ post_approve — chỉ gọi từ app/mcp_server.py, cổng
        đã kiểm “tự xác nhận đăng bài” hoặc Quản trị bấm Cho phép). Chỉ bài trong không gian Máy chủ (Claude / cửa sổ app
        trên máy chủ tạo); bài của tài khoản nhân viên → Quản trị duyệt tay. Bài có ảnh / video: phải text_checked=True.
        Mọi lần gọi (kể cả bị từ chối) ghi Nhật ký thao tác."""
        from .. import audit, users

        pid = str(pid or "")
        if users.current() is not None:  # tên bắt đầu “_” → web / app_call không gọi được; chặn thêm cho chắc
            return _fail("Lệnh này chỉ dùng qua MCP")
        info = {}
        res = self._mcp_approve_run(pid, page_ids, when, at, text_checked, by, info)
        audit.record("mcp_post_approve", f"{info.get('title') or pid} ({pid})",
                     {"when": when or info.get("when"), "page_ids": page_ids or info.get("page_ids"),
                      "text_checked": bool(text_checked), "by": by},
                     ok=bool(res.get("ok")), error=str(res.get("error") or ""))
        self._emit("posts_changed", {})
        return res

    def _mcp_approve_run(self, pid, page_ids, when, at, text_checked, by, info: dict) -> dict:
        from .. import post_review, users

        with users.as_space(""):
            post = next((p for p in self._posts.list() if p.get("id") == pid), None)
        if post is None:
            for sp in users.all_spaces()[1:]:
                with users.as_space(sp):
                    if any(p.get("id") == pid for p in self._posts.list()):
                        return _fail(f"Bài này của tài khoản “{sp}” — Claude / Codex chỉ duyệt bài do Claude / máy chủ tạo; "
                                     "bài của nhân viên Quản trị duyệt tay trong app (Duyệt & Nhật ký)")
            return _fail("Không tìm thấy bài đăng (id từ posts_list)")
        rv = post.get("review") or {}
        info.update(title=post.get("title"), when=rv.get("when"), page_ids=rv.get("page_ids"))
        if post.get("status") != "pending":
            return _fail(f"Bài không ở trạng thái Chờ duyệt (đang: {post.get('status')}) — đăng bài thường dùng post_publish")
        with users.as_space(""):
            if self._posts.has_media(pid):
                if text_checked is not True:
                    return _fail("Bài có ảnh / video: xem từng ảnh / video trước (file_link với đường dẫn trong posts_list → "
                                 "media), soát tên sản phẩm, giá, số điện thoại, chính tả chữ trên hình; đúng hết mới gọi lại "
                                 "với text_checked=true. Sai → báo người dùng, không duyệt.")
                res = self._post_call("post", self._posts.text_ok, pid, by)
                if not res.get("ok"):
                    return res
            with post_review.approved_as(by, "mcp"):
                return self._post_call("result", self._posts.approve, pid, [str(i) for i in page_ids or [] if i] or None,
                                       str(when or ""), int(at) if at else None)

    def admin_post_reject(self, space: str, pid: str) -> dict:
        from .. import audit, users

        bad = self._review_guard()
        if bad:
            return bad
        by = audit.who_label()
        with users.as_space(str(space or "")):
            res = self._post_call("post", self._posts.reject, str(pid), by)
        self._emit("posts_changed", {})
        return res

    def admin_review_config(self, review_all: bool | None = None, off: list | None = None) -> dict:
        """Bật / tắt “Mọi Fanpage phải duyệt” + danh sách page miễn duyệt (page thử nghiệm)."""
        from .. import post_review
        from ..config import settings

        bad = self._review_guard()
        if bad:
            return bad
        values = {}
        if review_all is not None:
            values["post_review_all"] = bool(review_all)
        if off is not None:
            values["post_review_off"] = sorted({str(x) for x in off if x})[:500]
        if values:
            settings.update(values)
        return _ok(review=post_review.config())
