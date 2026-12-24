"""Cài đặt người dùng, lưu ở %APPDATA%/VideoAgent/settings.json."""
import json
import threading
from pathlib import Path

from . import secret_store
from .paths import DATA_DIR

SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULTS = {
    "pronounce": "KINGER = Kinh gơ",  # 🗣 từ điển phát âm (mỗi dòng "viết = đọc") — áp cho giọng đọc, phụ đề giữ chữ gốc
    "output_dir": str(Path.home() / "Videos" / "VideoAgent"),
    "browser_engine": "cdp",  # cdp = Chrome thật (cờ tối thiểu, không headless) · playwright = cách cũ
    "browser_keepalive": False,  # kiểu HaoHao: giữ Chrome mở sẵn cho mỗi profile, task dùng lại (cần chế độ cdp)
    "show_browser": False,  # cài đặt chung: hiện cửa sổ Chrome khi model chạy qua trình duyệt (tắt = chạy ẩn, ẩn cả icon taskbar)
    "provider": "gemini_browser",
    "gemini_api_key": "",
    "gemini_model": "gemini-2.5-flash",
    "veo_model": "veo-3.1-generate-preview",  # model Veo khi tạo video AI bằng Gemini API
    # 🎥 màn Grok Canvas: model định sẵn (Cài đặt của màn) + profile trình duyệt từng loại ("" = tự chọn profile)
    "fcanvas_model_text": "chatgpt_browser", "fcanvas_model_image": "chatgpt_browser",
    "fcanvas_model_video": "grok_browser", "fcanvas_model_assist": "claude_browser",
    # 📋 tác vụ Canvas: số tác vụ chạy cùng lúc (còn lại chờ) — Canvas / Grok Canvas
    "canvas_task_parallel": 2, "fcanvas_task_parallel": 2,
    # 🧠 cách gọi model CHỮ: CỐ ĐỊNH — Claude qua CLI (Claude Code), mọi hãng khác qua trình duyệt (cli_chat.mode);
    # các khoá llm_mode_* chỉ còn để đọc file cũ. Claude CLI lỗi → lượt đó chạy claude.ai trên trình duyệt (llm_cli_fallback)
    "llm_mode_claude": "cli", "llm_mode_chatgpt": "browser", "llm_mode_gemini": "browser", "llm_mode_grok": "browser",
    "llm_cli_fallback": True,
    "grok_cli_key": "",  # xAI API key cho Grok CLI (chỉ truyền vào lượt chạy Grok CLI)
    # 🎬 Trợ lý TVC: Claude Code chạy skill tvc-livestream-capcut — thư mục làm việc ("" = D:/CapCut), model Claude ("" = mặc
    # định của Claude Code)
    "tvc_root": "", "tvc_claude_model": "", "tvc_rubric": "",
    # 🔌 VideoAgent MCP: cổng cho Claude Code điều khiển app (127.0.0.1, có mã bí mật) — mặc định tắt
    "mcp_server_on": False, "mcp_server_port": 47863, "mcp_server_groups": ["read", "draft", "spend", "publish"],
    "mcp_server_full": False, "mcp_server_self_publish": False,  # 📣 Claude / Codex tự xác nhận đăng bài (không hỏi trên app)
    "mcp_server_remote": False,  # 🌍 cho Claude ở máy khác nối qua ngrok (/mcp)
    # 💰 duyệt chi quảng cáo (ad_spend.py): trần ngân sách VND/ngày; khoá chi = chỉ tạo tạm dừng, không duyệt được
    "ads_daily_cap": 1000000, "ads_spend_lock": False,  # ⚡ Toàn quyền cho Claude / Codex: nhóm tốn lượt không hỏi (đăng / QC / xoá vẫn hỏi)
    "post_review_all": True, "post_review_off": [],  # 📝 mọi Fanpage phải Quản trị duyệt bài (trừ page miễn duyệt)
    "ngrok_on": False, "ngrok_domain": "", "ngrok_auto": False,  # 🌍 ngrok (mặc định tắt)
    "update_repo": "", "update_auto_check": True,  # ⬆ cập nhật trong app ("" = repo mặc định trong app/updater.py)
    "web_access_on": False, "web_access_port": 47870,  # 🌐 Giao diện Web (app/web_access.py) — mặc định tắt
    # 🖥 Chế độ Máy chủ (app/server_mode.py): người dùng chỉ dùng Web; kiểm tra đăng nhập profile mỗi N phút (0 = tắt)
    "server_mode": True, "srv_check_min": 60,
    # 🔒 màn bị khoá bằng mật khẩu quản trị (Cài đặt → Bảo mật → Khoá màn hình) — mã màn (data-view) ở thanh bên
    "locked_screens": [],
    "fcanvas_profile_text": "", "fcanvas_profile_image": "", "fcanvas_profile_video": "", "fcanvas_profile_assist": "",
    "flow_project_url": "",  # 🎬 Google Flow: dự án app dùng chung cho mọi video (tự nhớ lần đầu tạo; xoá trống = tạo dự án mới)
    "openai_api_key": "",  # dùng chung: Tạo hình ảnh (GPT Image) + model văn bản OpenAI (Chiến dịch, Tạo content)
    "anthropic_api_key": "",  # Claude: Chiến dịch, Tạo content, Workflow
    "heygen_api_key": "",  # 🧑‍💼 khối Video HeyGen (Canvas / Workflow) — app/llm/heygen_api.py
    "use_api_models": False,  # 🔑 tắt = CHỈ dùng model trình duyệt: ẩn + không dùng mọi khoá API (app/api_mode.py)
    "openai_image_model": "gpt-image-1",  # model chính của trang Tạo hình ảnh
    "gemini_image_model": "gemini-2.5-flash-image",
    "last_image_form": {},
    # Model AI dùng chung (Cài đặt → Model AI): mọi màn hình dùng chung, trừ trang đặc thù (Workflow từng nút…)
    "model_text": "chatgpt_browser",  # viết storyboard, phân tích / viết lại ý tưởng, mô tả nhân vật, content, chiến dịch
    "model_text_profile": "",
    "model_image": "",  # trống = model của lần Tạo hình ảnh gần nhất (hoặc GPT Image API)
    "model_image_profile": "",
    "model_video": "grok_browser",
    "model_video_profile": "",
    "model_post": "claude_browser",  # hậu kỳ AI
    "model_post_profile": "",
    "model_vision": "gemini_browser",  # phân tích video tham khảo (cần model xem được hình)
    "browser_channel": "chrome",  # chrome | msedge | chromium
    "fps": 30,
    "max_parallel_video": 2,  # số video tạo song song tối đa
    "max_parallel_image": 2,  # số tác vụ tạo ảnh song song tối đa
    "max_parallel_studio": 2,  # số dự án Studio chạy song song
    "max_parallel_workflow": 1,  # số lượt Workflow chạy song song
    "max_parallel_campaign": 2,  # số chiến dịch chạy song song
    "music_dir": "",
    "bgm_volume": 0.12,
    "cleanup_temp": True,
    "splash_seconds": 1,
    "menus": {},  # Cài đặt → Chức năng: {view: true/false} bật / tắt từng mục menu (thiếu = theo mặc định)  # màn Loading khi mở app: hiện tối thiểu bấy nhiêu giây (0 = vào ngay khi tải xong)
    "adreq_account": "",  # Trợ lý quảng cáo → Chat với Claude: tài khoản quảng cáo dùng lần trước
    # Zalo (zca-js, không chính thức): nghe tin nhóm → yêu cầu quảng cáo chờ duyệt
    "zalo_listen": False,
    "zalo_groups": [],  # id nhóm Zalo được theo dõi (chọn thêm từ danh sách)
    # tên nhóm cần nghe (mỗi dòng 1 nhóm; không phân biệt dấu / hoa thường; gõ phần đầu tên cũng khớp)
    "zalo_group_names": "VIDEO, HÌNH ẢNH, BÀI VIẾT PR",
    "zalo_auto": "rules",  # off | rules | claude
    "zalo_chat_id": "",  # cuộc trò chuyện Claude dành cho tin Zalo
    "zalo_show_claude": True,  # chế độ claude: hiện cửa sổ Claude (để bấm cho phép công cụ MCP)
    "assist_mcp": False,  # Trợ lý Canvas: cho Claude CHỈ ĐỌC dữ liệu qua connector MCP của claude.ai
    "assist_mcp_note": "",  # ghi chú nguồn dữ liệu cho trợ lý (VD "Drive thư mục Sản phẩm, bảng giá trên Sheets")
    "license_server": "",  # để trống = chế độ phát triển (bỏ qua license)
    "last_form": {},
}


def clean_api_key(value) -> str:
    """Khoá API dán vào ô Cài đặt hay dính khoảng trắng / xuống dòng / chữ thừa (dán 2 lần, dán kèm ghi chú).
    API (OpenAI, Anthropic, Gemini) báo sai khoá nếu gửi nguyên chuỗi → lấy đúng 1 khoá: phần bắt đầu bằng sk- (OpenAI,
    Anthropic) hoặc AIza (Gemini) nếu có, không thì phần đầu tiên; bỏ dấu nháy bao quanh."""
    raw = str(value or "").strip().strip("\"'")
    parts = raw.split()
    if len(parts) <= 1:
        return raw
    return next((p for p in parts if p.startswith(("sk-", "AIza"))), parts[0]).strip("\"'")


def _is_secret(path: tuple) -> bool:
    """🔒 Khoá nào trong settings.json được mã hoá DPAPI: mọi …_api_key và khoá xAI của Grok CLI."""
    return len(path) == 1 and (path[0].endswith("_api_key") or path[0].endswith("_cli_key"))


class Settings:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data = dict(DEFAULTS)
        plain = False
        if SETTINGS_FILE.exists():
            try:
                disk = json.loads(SETTINGS_FILE.read_text("utf-8"))
                plain = isinstance(disk, dict) and secret_store.has_plain(disk, _is_secret)
                self._data.update(secret_store.unseal_tree(disk)[0] if isinstance(disk, dict) else {})
            except (OSError, json.JSONDecodeError):
                pass
        for key in [k for k in self._data if k.endswith("_api_key")]:  # khoá lưu từ trước dính khoảng trắng / chữ thừa
            self._data[key] = clean_api_key(self._data[key])
        if plain:  # 🔒 khoá API / xAI cũ còn chữ thường trong settings.json → chuyển sang mã hoá DPAPI ngay
            secret_store.backup_once(SETTINGS_FILE)
            with self._lock:
                self._write()

    def reload(self) -> list[str]:
        """⟳ Làm mới: đọc lại settings.json (file bị sửa từ ngoài / chép từ máy khác) → TÊN các khoá đã đổi
        (không trả giá trị — tránh lộ khoá API). File hỏng → giữ nguyên cài đặt đang dùng."""
        if not SETTINGS_FILE.exists():
            return []
        try:
            disk = json.loads(SETTINGS_FILE.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(disk, dict):
            return []
        disk = secret_store.unseal_tree(disk)[0]
        with self._lock:
            new = dict(DEFAULTS)
            new.update(disk)
            for key in [k for k in new if k.endswith("_api_key")]:
                new[key] = clean_api_key(new[key])
            changed = sorted(k for k in set(new) | set(self._data) if new.get(k) != self._data.get(k))
            self._data = new
        return changed

    @staticmethod
    def _api_off() -> bool:
        return True  # 🔑 app CHỈ dùng model trình duyệt (Claude: CLI) — đã bỏ mọi tuỳ chọn API key (app/api_mode.py)

    def get(self, key: str, default=None):
        if key.endswith("_api_key") and self._api_off():  # 🔑 chỉ dùng model trình duyệt → không khoá API nào được dùng
            return ""
        value = self._data.get(key, DEFAULTS.get(key, default))
        return clean_api_key(value) if key.endswith("_api_key") else value  # khoá đã lưu từ trước vẫn được làm sạch

    def all(self) -> dict:
        data = {**self._data, "use_api_models": False}
        if self._api_off():  # khoá API đang ẩn → không gửi lên giao diện
            data.update({k: "" for k in data if k.endswith("_api_key")})
        return data

    def update(self, values: dict) -> dict:
        with self._lock:
            off = self._api_off()  # trạng thái TRƯỚC lần lưu này: ô khoá đang ẩn / che → không bao giờ ghi khoá
            for key, value in (values or {}).items():
                if (key.endswith("_api_key") and off) or key == "use_api_models":  # không bật lại API được
                    continue
                if key in DEFAULTS:
                    self._data[key] = clean_api_key(value) if key.endswith("_api_key") else value
            self._write()
        return self.all()

    def _write(self) -> None:
        """Ghi settings.json — khoá API / xAI luôn ghi ở dạng đã mã hoá DPAPI (gọi trong self._lock)."""
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        sealed = secret_store.seal_tree(self._data, _is_secret)
        tmp.write_text(json.dumps(sealed, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(SETTINGS_FILE)

    @property
    def output_dir(self) -> Path:
        """Thư mục lưu video của KHÔNG GIAN đang dùng: Máy chủ = thư mục đã chọn; tài khoản web = <thư mục>/_users/<tên>."""
        from .users import scoped

        path = scoped(Path(self.get("output_dir")).expanduser())
        path.mkdir(parents=True, exist_ok=True)
        return path


settings = Settings()
