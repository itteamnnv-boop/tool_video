"""HTTP server nội bộ (127.0.0.1): phục vụ giao diện, file video (hỗ trợ Range để tua) và xem trước template."""
import gzip
import logging
import mimetypes
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .config import settings
from .paths import CACHE_DIR, UI_DIR
from .pipeline import ASPECTS
from .templates_registry import registry
from .pipeline.scene_context import build_context

log = logging.getLogger(__name__)
CHUNK = 256 * 1024
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "application/javascript; charset=utf-8", ".json": "application/json",
         ".mp4": "video/mp4", ".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml",
         ".mp3": "audio/mpeg", ".wav": "audio/wav"}
SAMPLE_SCENE = {
    "kicker": "CUNG CẦU CHAO ĐẢO", "headline": "Thị trường biến động mạnh hôm nay", "highlight": "biến động",
    "subtext": "Nhà đầu tư nín thở dõi theo từng nhịp nhảy múa của bảng điện tử.", "stat": "+3,2%",
    "trend": "up", "duration": 8,
}


# ⚡ giao diện: js / css / html nén gzip (nhớ bản nén theo mtime) — 1,7 MB → ~0,5 MB mỗi lần tải trang
GZIP_EXT = (".html", ".css", ".js", ".json", ".svg")
_GZ: dict[str, tuple[tuple, bytes]] = {}
_GZ_LOCK = threading.Lock()
_ASSET_RE = re.compile(r'(<(?:script|link)\b[^>]*?\b(?:src|href)=")([\w./-]+\.(?:js|css))(")')


def _gzipped(path: Path, st) -> bytes:
    key = (st.st_mtime_ns, st.st_size)
    with _GZ_LOCK:
        hit = _GZ.get(str(path))
    if hit and hit[0] == key:
        return hit[1]
    data = gzip.compress(path.read_bytes(), 6)
    with _GZ_LOCK:
        _GZ[str(path)] = (key, data)
    return data


def versioned(html: str) -> str:
    """⚡ js / css của giao diện gắn ?v=<phiên bản app> → trình duyệt giữ lại (không tải lại khi F5); lên bản mới là đổi
    URL → tải bản mới ngay. index.html luôn no-store."""
    from . import __version__

    return _ASSET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={__version__}{m.group(3)}", html)


def preview_html(template_id: str, aspect: str) -> str | None:
    template = registry.get(template_id)
    if template is None:
        return None
    scenes = [{**SAMPLE_SCENE, "index": i} for i in range(1, 5)]
    job = {"id": "preview", "title": "Xem trước template", "aspect": aspect if aspect in ASPECTS else "9:16",
           "scenes": scenes}
    return registry.render(template, build_context(job, scenes[0]))


class Handler(BaseHTTPRequestHandler):
    HOST = True  # máy chủ nội bộ của cửa sổ app → không gian cửa sổ app đang xem (Giao diện Web: theo người đăng nhập)

    def log_message(self, fmt, *args) -> None:
        log.debug(fmt, *args)

    def do_GET(self) -> None:
        if self.HOST:
            from .users import mark_host

            mark_host(True)
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        if path in ("/", "/index.html"):  # ⚡ js / css gắn phiên bản → trình duyệt giữ lại
            return self._send_bytes(versioned((UI_DIR / "index.html").read_text("utf-8")).encode("utf-8"), TYPES[".html"])
        if path.startswith("/tpl/") and "/asset/" in path:
            template_id, name = path[len("/tpl/"):].split("/asset/", 1)
            template = registry.get(template_id)
            if template is None:
                return self.send_error(404)
            target = (template.path / name).resolve()
            if (not target.is_relative_to(template.path.resolve()) or not target.is_file()
                    or target.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")):
                return self.send_error(404)
            return self._send_file(target)
        if path.startswith("/tpl/") and path.endswith("/thumb"):
            template = registry.get(path[len("/tpl/"):-len("/thumb")])
            if template is None or template.thumb is None:
                return self.send_error(404)
            return self._send_file(template.thumb)
        if path.startswith("/tpl/") and path.endswith("/preview"):
            aspect = parse_qs(parts.query).get("aspect", ["9:16"])[0]
            html = preview_html(path[len("/tpl/"):-len("/preview")], aspect)
            if html is None:
                return self.send_error(404)
            return self._send_bytes(html.encode("utf-8"), TYPES[".html"])
        if path.startswith("/campaign-lib/"):
            # Thư viện chiến dịch: chỉ phục vụ ẢNH (không bao giờ trả keys.json hay file JSON khác)
            if Path(path).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                return self.send_error(404)
            from .campaign import store as campaign_store

            base, rel = campaign_store.LIB, path[len("/campaign-lib/"):]
        elif path.startswith("/cast/"):
            # Nhân vật & Layout: chỉ phục vụ ẢNH (không bao giờ trả item.json)
            if Path(path).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                return self.send_error(404)
            from .cast import CAST_DIR

            base, rel = CAST_DIR, path[len("/cast/"):]
        elif path.startswith("/kind-frame/"):
            # 📸 khung mẫu của mẫu dự án Studio (chỉ ảnh)
            if Path(path).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                return self.send_error(404)
            from .studio_kinds import FRAMES_DIR  # 👥 theo không gian

            base, rel = FRAMES_DIR, path[len("/kind-frame/"):]
        elif path.startswith("/post-media/"):
            # Quản lý bài đăng: chỉ phục vụ ảnh / video của bài (không bao giờ trả posts.json)
            if Path(path).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm", ".m4v"):
                return self.send_error(404)
            from . import users
            from .posts import MEDIA_DIR

            base, rel = MEDIA_DIR, path[len("/post-media/"):]
            sp = parse_qs(parts.query).get("sp", [None])[0]  # 📝 Quản trị xem ảnh / video bài Chờ duyệt của người khác
            u = users.current()
            if sp is not None and (u is None or users.perms(u)["admin"]) and sp in users.all_spaces():
                with users.as_space(sp):
                    base = Path(str(MEDIA_DIR))
        elif path.startswith("/tvc/"):
            # 🎬 Trợ lý TVC: ảnh / clip / preview của dự án trong thư mục gốc TVC (không trả *.json, *.md…)
            from .tvc_assistant import MEDIA_EXT

            if Path(path).suffix.lower() not in MEDIA_EXT:
                return self.send_error(404)
            from .users import scoped

            base, rel = scoped(Path(str(settings.get("tvc_root") or "D:/CapCut")).expanduser()), path[len("/tvc/"):]
        elif path.startswith("/media/"):
            base, rel = settings.output_dir, path[len("/media/"):]
        else:
            base, rel = UI_DIR, path.lstrip("/") or "index.html"
        base = base.resolve()
        target = (base / rel).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            return self.send_error(404)
        size = parse_qs(parts.query).get("thumb", [""])[0]
        if size.isdigit() and target.suffix.lower() in THUMB_EXT:  # ảnh thu nhỏ cho lưới (đỡ giải mã ảnh gốc vài MB)
            thumb = make_thumb(target, int(size))
            if thumb is not None:
                return self._send_file(thumb, cache=True)
        # ⚡ js / css của giao diện có ?v=<phiên bản> → cho giữ lâu (URL đổi theo bản app)
        self._send_file(target, cache=base == UI_DIR.resolve() and "v" in parse_qs(parts.query)
                        and target.suffix.lower() in (".js", ".css"))

    def _gzip_ok(self) -> bool:
        return "gzip" in self.headers.get("Accept-Encoding", "").lower()

    def _send_bytes(self, body: bytes, ctype: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if len(body) > 1024 and self._gzip_ok() and ctype.split(";")[0] in ("text/html", "application/json"):
            body = gzip.compress(body, 6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, cache: bool = False) -> None:
        st = path.stat()
        size = st.st_size
        ctype = TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        # ⚡ tệp chữ của giao diện (js / css / html…) → gửi bản nén gzip khi trình duyệt nhận được (không áp cho Range)
        if (size > 1024 and path.suffix.lower() in GZIP_EXT and not self.headers.get("Range") and self._gzip_ok()
                and path.resolve().is_relative_to(UI_DIR.resolve())):
            body = _gzipped(path, st)
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable" if cache else "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                pass
            return
        start, end, status = 0, size - 1, 200
        match = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if match and size:
            first, last = match.groups()
            if first:
                start, end = int(first), min(int(last) if last else size - 1, size - 1)
            elif last:
                start = max(0, size - int(last))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        # ảnh thu nhỏ: URL đã kèm v=<mtime> + cỡ → cho trình duyệt giữ lại, quay lại màn không tải lại
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if cache else "no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as fh:
                fh.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = fh.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass  # trình phát video huỷ request khi tua


THUMB_EXT = (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm", ".m4v")
VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")
THUMB_DIR = CACHE_DIR / "thumbs"
_THUMB_LOCK = threading.Lock()
_THUMB_SLOTS = threading.Semaphore(4)  # lưới lớn mở lần đầu: tối đa 4 ảnh / ffmpeg tạo cùng lúc


def make_thumb(src: Path, size: int) -> Path | None:
    """Như _make_thumb, giới hạn số lượt tạo cùng lúc (ảnh đã có trong cache trả ngay)."""
    with _THUMB_SLOTS:
        return _make_thumb(src, size)


def _make_thumb(src: Path, size: int) -> Path | None:
    """Ảnh thu nhỏ JPEG (cạnh dài ≤ size, 64–1024 px) cache ở CACHE_DIR/thumbs theo đường dẫn + mtime + cỡ. Video → ảnh
    bìa lấy 1 khung hình (ffmpeg) — lưới không phải tải cả thẻ <video>. Lỗi → None (bên gọi trả file gốc)."""
    import hashlib

    size = max(64, min(1024, size))
    try:
        st = src.stat()
    except OSError:
        return None
    key = hashlib.sha1(f"{src}|{st.st_mtime_ns}|{st.st_size}|{size}".encode("utf-8")).hexdigest()
    out = THUMB_DIR / key[:2] / f"{key}.jpg"
    if out.is_file():
        return out
    if src.suffix.lower() in VIDEO_EXT:
        from . import ffmpeg

        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f"{key}.{threading.get_ident()}.tmp.jpg")
        scale = f"scale=w={size}:h={size}:force_original_aspect_ratio=decrease"
        for seek in ("0.5", "0"):  # video quá ngắn → lấy khung đầu
            try:
                ffmpeg.run(["-ss", seek, "-i", str(src), "-frames:v", "1", "-vf", scale, "-q:v", "4", str(tmp)])
            except Exception:
                continue
            if tmp.is_file() and tmp.stat().st_size:
                with _THUMB_LOCK:
                    tmp.replace(out)
                return out
        tmp.unlink(missing_ok=True)
        return None
    try:
        from PIL import Image

        with Image.open(src) as im:
            im.draft("RGB", (size, size))  # JPEG: giải mã sẵn ở cỡ nhỏ → nhanh
            im.thumbnail((size, size))
            if im.mode != "RGB":
                bg = Image.new("RGB", im.size, (11, 15, 12))  # nền tối của app cho ảnh trong suốt
                bg.paste(im, mask=im.convert("RGBA").split()[-1])
                im = bg
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(f".{threading.get_ident()}.tmp")
            im.save(tmp, "JPEG", quality=82, optimize=True)
        with _THUMB_LOCK:
            tmp.replace(out)
        return out
    except Exception:  # ảnh hỏng / định dạng lạ → dùng ảnh gốc
        log.debug("Không tạo được ảnh thu nhỏ %s", src, exc_info=True)
        return None


def start_server() -> str:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True, name="http").start()
    return f"http://127.0.0.1:{httpd.server_address[1]}/"
