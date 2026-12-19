"""Tiến trình chung của hệ thống (nút ⏳ trên thanh tiêu đề): gom mọi tác vụ đang chạy / đang chờ / vừa xong của các màn
— Tạo video, Tạo ảnh, Studio, Chiến dịch, Workflow, Canvas, Nhân vật & Layout, bài đăng lên lịch. Chỉ đọc trạng thái trong bộ nhớ (không đọc đĩa) để gọi thường xuyên vẫn nhẹ."""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from .common import _fail, _ok

RECENT = 12  # số tác vụ đã kết thúc hiển thị ở mục "Gần đây"
RECENT_MS = 6 * 3600 * 1000  # chỉ lấy tác vụ kết thúc trong 6 giờ qua

# trạng thái riêng của từng nguồn → nhóm chung: running | queued | done | failed | cancelled
_POOL = {"queued": "queued", "running": "running", "done": "done", "error": "failed", "cancelled": "cancelled"}


def _ms(value) -> int:
    """created_at chuỗi ISO hoặc mili-giây → mili-giây."""
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(datetime.fromisoformat(str(value)).timestamp() * 1000)
    except ValueError:
        return 0


VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
MAX_RESULTS = 4


def _kind(name: str) -> str:
    ext = Path(str(name).split("?")[0]).suffix.lower()
    return "video" if ext in VIDEO_EXT else "image" if ext in IMAGE_EXT else ""


def _pool_results(result) -> list:
    """Kết quả TaskPool (dict tuỳ màn) → [{kind, url}]: final_url (video), files[].url (ảnh), url / video_url."""
    if not isinstance(result, dict):
        return []
    out = []
    if result.get("final_url") and result.get("has_final", True):
        out.append({"kind": "video", "url": result["final_url"]})
    for key in ("video_url", "url"):
        if isinstance(result.get(key), str) and _kind(result[key]):
            out.append({"kind": _kind(result[key]), "url": result[key]})
    for f in result.get("files") or []:
        url = f.get("url") if isinstance(f, dict) else ""
        if url and _kind(url):
            out.append({"kind": _kind(url), "url": url})
    return out[:MAX_RESULTS]


def _first_line(text, n: int = 90) -> str:
    line = next((x.strip() for x in str(text or "").splitlines() if x.strip()), "")
    return line if len(line) <= n else line[: n - 1] + "…"


CLI_WEB_LOGIN = ("Đăng nhập Claude Code cần làm 1 lần NGAY TRÊN MÁY CHỦ (Remote Desktop vào máy chủ → mở Terminal → chạy "
                 "`claude` rồi /login). Phiên tự gia hạn; kiểm tra bằng nút Thử. Giao diện Web không mở được Terminal của máy chủ.")


class SystemApi:
    # ---- 🧠 model chữ qua CLI (Cài đặt → Trình duyệt → Cách gọi model chữ)
    def llm_cli_status(self, refresh: bool = False) -> dict:
        """Mỗi hãng: đã cài CLI chưa, phiên bản, lệnh cài / đăng nhập + đang chọn Trình duyệt hay CLI (không gọi model)."""
        from ..config import settings
        from ..llm import cli_chat

        from ..llm import cli_install

        if refresh:
            cli_install.refresh_path()
        return _ok(clis=[{**cli_chat.status(site, bool(refresh)), "mode": cli_chat.mode(settings, site),
                          "npm_pkg": cli_chat.NPM_PKG.get(site, ""), "can_login": site in cli_chat.LOGIN_ARGS}
                         for site in (cli_chat.ONLY_CLI,)], fallback=settings.get("llm_cli_fallback", True) is not False,
                   node=cli_install.node_status(), job=cli_install.job(),
                   python=cli_install.python_status(bool(refresh)),  # Python 3.10+ trên máy
                   grok_key=bool(cli_chat.grok_key()))  # Cài đặt / GROK_API_KEY / ~/.grok/user-settings.json

    def _settings_locked(self) -> dict | None:
        """Cài / cập nhật / đăng nhập CLI nằm trong Cài đặt → cần Cài đặt đang mở khoá (đã đặt mật khẩu)."""
        lock = self._admin_lock()
        if lock.has_password() and not lock.unlocked():
            return {"ok": False, "locked": True, "error": "Cài đặt đang khoá — nhập mật khẩu quản trị"}
        lock.touch()
        return None

    def llm_cli_node(self) -> dict:
        """Node.js / npm / winget / PowerShell có trên máy không (để cài CLI)."""
        from ..llm import cli_install

        return _ok(node=cli_install.node_status())

    def llm_cli_install(self, site: str, action: str = "install") -> dict:
        """⬇ Cài / ⟳ cập nhật CLI (npm) hoặc Node.js / Python (action="node" / "python") — chạy nền."""
        from ..llm import cli_install

        locked = self._settings_locked()
        if locked:
            return locked
        if action not in ("install", "update", "node", "python"):
            return {"ok": False, "error": "Thao tác không hợp lệ"}
        try:
            return _ok(job=cli_install.start(str(site or ""), action))
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc)}

    def llm_cli_job(self) -> dict:
        from ..llm import cli_install

        return _ok(job=cli_install.job())

    def llm_cli_cancel(self) -> dict:
        from ..llm import cli_install

        return _ok(cancelled=cli_install.cancel())

    def llm_cli_login(self, site: str) -> dict:
        """🔑 Mở cửa sổ Terminal chạy lệnh đăng nhập CLI (đăng nhập cần tương tác trên trình duyệt)."""
        from ..llm import cli_install

        from .. import osutil

        if osutil.in_web():  # 🌐 Terminal đăng nhập sẽ mở trên màn hình máy chủ — người dùng Web không thấy
            return {"ok": False, "error": CLI_WEB_LOGIN}
        locked = self._settings_locked()
        if locked:
            return locked
        try:
            return _ok(**cli_install.login(str(site or "")))
        except (RuntimeError, OSError) as exc:
            return {"ok": False, "error": str(exc)}

    def llm_cli_quota_clear(self, site: str) -> dict:
        """⏳ Bỏ trạng thái "CLI hết lượt" (đã nạp thêm credit / đổi tài khoản) → lượt sau thử lại CLI."""
        from ..llm import cli_chat

        cli_chat.clear_exhausted(str(site or ""))
        return _ok(cleared=True)

    def llm_cli_test(self, site: str, key: str = "") -> dict:
        """Thử CLI bằng 1 câu rất ngắn (TỐN 1 lượt của hãng đó — giao diện hỏi xác nhận trước).
        key: xAI key đang gõ ở ô Grok (chưa Lưu) — chỉ dùng cho lượt thử này, không lưu, không trả về giao diện."""
        from ..llm import cli_chat
        from ..llm.base import LLMError

        if site not in cli_chat.CLIS:
            return {"ok": False, "error": "Hãng không hợp lệ"}
        t0 = time.time()
        try:
            text = cli_chat.run(site, "Chỉ trả lời đúng một từ: OK", timeout_s=180,
                                grok_key_override=str(key or "") if site == "grok" else "")
        except LLMError as exc:
            return {"ok": False, "error": str(exc)}
        return _ok(reply=text[:200], secs=round(time.time() - t0, 1))

    def _file_results(self, paths) -> list:
        """File trong thư mục lưu → [{kind, url, path}] (URL /media/ của server nội bộ)."""
        base, out = Path(self._settings_output()), []
        for f in paths or []:
            p = Path(f)
            if not _kind(p.name) or not p.is_file():
                continue
            try:
                url = f"/media/{p.relative_to(base).as_posix()}?v={int(p.stat().st_mtime)}"
            except ValueError:
                continue
            out.append({"kind": _kind(p.name), "url": url, "path": str(p)})
        return out[:MAX_RESULTS]

    def _settings_output(self) -> str:
        from ..config import settings
        return settings.output_dir

    def _results(self, item: dict) -> None:
        """Gắn kết quả + cách mở thư mục cho tác vụ đã xong (chỉ gọi cho ≤ RECENT mục — có đọc đĩa)."""
        src, raw = item["source"], item.pop("_raw", None)
        if src == "post":
            item["results"] = []
        else:
            item["results"] = _pool_results(raw)
            rid = raw.get("id") if isinstance(raw, dict) else ""
            if rid and src == "video":
                item["folder"] = {"api": "open_video_folder", "args": [rid]}
            elif rid and src == "image":
                item["folder"] = {"api": "open_images_folder", "args": [rid]}
        for r in item["results"]:
            r.pop("path", None)

    def _pools(self) -> list:
        """(mã nguồn, tên hiển thị, màn mở khi bấm, TaskPool)."""
        return [("video", "Tạo video", "create", self._runner.pool),
                ("image", "Tạo hình ảnh", "images", self._images.pool),
                ("studio", "Studio", "studio", self._studio.pool),
                ("campaign", "Chiến dịch", "camp-list", self._campaigns.pool),
                ("workflow", "Workflow", "wf-list", self._workflows.pool),
                ("canvas", "Canvas", "canvas", self._canvas.pool),  # lượt chạy / khối Canvas xong, lỗi → 🔔 thông báo
                ("cast", "Nhân vật & Layout", "cast", self._cast.pool)]

    def system_progress(self) -> dict:
        items = []
        for src, label, view, pool in self._pools():
            for t in pool.list():
                items.append({"source": src, "label": label, "view": view, "id": t["id"], "title": t.get("title") or "",
                              "status": _POOL.get(t.get("status"), "running"), "pct": float(t.get("pct") or 0),
                              "text": t.get("error") or t.get("status_text") or "", "created": _ms(t.get("created_at")),
                              "started": 0, "cancel": True, "_raw": t.get("result"), "owner": t.get("owner") or ""})
        items += self._post_items()
        now = int(time.time() * 1000)
        active = [i for i in items if i["status"] in ("running", "queued")]
        active.sort(key=lambda i: (i["status"] != "running", i["created"]))
        ended = [i for i in items if i["status"] not in ("running", "queued")
                 and now - (i.get("finished") or i["created"] or now) < RECENT_MS]
        ended.sort(key=lambda i: -(i.get("finished") or i["created"]))
        ended = ended[:RECENT]
        for i in ended:
            if i["status"] == "done":
                self._results(i)
        for i in items:
            i.pop("_raw", None)
        from ..users import store as user_store  # 👥 tên hiển thị của người tạo (cột "ai tạo" ở ⏳)

        owners = {u["username"]: u["name"] for u in user_store().list()}
        return _ok(running=sum(i["status"] == "running" for i in active), queued=sum(i["status"] == "queued" for i in active),
                   active=active, recent=ended, now=now, owners=owners)

    def _post_items(self) -> list:
        """Bài lên lịch (app tự đăng): đang chờ giờ → queued; vừa đăng theo lịch / lỗi / lỡ lịch → mục gần đây."""
        out = []
        with self._posts._lock:
            posts = self._posts._load()
        for p in posts:
            sch, auto = p.get("schedule"), p.get("auto")
            base = {"source": "post", "label": "Bài đăng · lịch", "view": "posts", "id": p["id"],
                    "title": f"📣 {p.get('title') or 'Bài đăng'}", "pct": 0, "started": 0,
                    "owner": p.get("owner") or ""}
            if sch and p.get("status") == "queued":
                when = datetime.fromtimestamp(sch["at"]).strftime("%H:%M %d/%m")
                out.append({**base, "status": "running" if sch.get("running") else "queued",
                            "text": f"Đăng lúc {when} → {', '.join(sch.get('pages') or [])}",
                            "created": int(sch["at"]) * 1000, "cancel": not sch.get("running")})
            elif auto:
                out.append({**base, "status": "done" if auto.get("ok") else "failed", "created": auto["at"],
                            "finished": auto["at"], "url": auto.get("url", ""), "cancel": False,
                            "text": auto.get("error") or f"{auto.get('how', 'Đã đăng theo lịch')}"})
        return out

    def system_cancel(self, source: str, item_id: str) -> dict:
        """Dừng 1 tác vụ từ bảng tiến trình chung."""
        if not str(item_id or "").strip():
            return _fail("Thiếu mã tác vụ")  # pool.cancel("") = huỷ TẤT CẢ — không cho đi đường này
        pools = {src: pool for src, _, _, pool in self._pools()}
        if source in pools:
            return _ok(cancelled=pools[source].cancel(str(item_id)))
        if source == "post":  # bài lên lịch → huỷ lịch (bài về Nháp, vẫn giữ trong Quản lý bài đăng)
            from ..posts import PostError

            try:
                self._posts.unschedule(str(item_id))
            except PostError as exc:
                return _fail(exc)
            return _ok(cancelled=1)
        return _fail("Tác vụ này không dừng được từ đây — mở màn của nó để dừng")
