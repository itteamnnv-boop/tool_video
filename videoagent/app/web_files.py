"""🌐 Giao diện Web — tải tệp về / xem thư mục thay cho "Mở thư mục / Mở tệp / Lưu" (Explorer, hộp thoại Lưu chỉ có
trên máy chạy app).

An toàn (mọi yêu cầu đều kiểm lại, không tin đường dẫn trình duyệt gửi):
- chỉ trong các thư mục gốc của app (dữ liệu app, thư mục video, thư mục TVC, thư mục nhạc);
- đúng KHÔNG GIAN của người đang đăng nhập: tài khoản → chỉ trong .../_users/<tên>/…; Máy chủ (Quản trị) → không vào
  _users/ của ai (Quản trị muốn xem của ai thì chuyển "xem không gian" như trong app);
- chỉ đuôi tệp media / tài liệu (không bao giờ .json cài đặt, cookie, khoá…), bỏ tên / thư mục nhạy cảm (token, hồ sơ Chrome…).
"""
from __future__ import annotations

import re
from pathlib import Path

from . import users
from .paths import DATA_DIR

EXTS = {
    "video": {".mp4", ".mov", ".webm", ".m4v", ".mkv", ".avi"},
    "image": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
    "audio": {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"},
    "doc": {".srt", ".vtt", ".ass", ".txt", ".md", ".csv", ".html", ".htm", ".pdf", ".docx", ".doc", ".xlsx", ".xls",
            ".pptx", ".zip"},
}
ALL_EXTS = set().union(*EXTS.values())
# tên tệp / thư mục không bao giờ phục vụ (kể cả đuôi hợp lệ)
DENY_NAME = re.compile(r"token|secret|cookie|password|passwd|credential|authtoken|signing|(^|[_\-. ])key([_\-. ]|$)", re.I)
# thư mục trong DATA_DIR không bao giờ phục vụ (đăng nhập web, tài khoản, ngrok, hồ sơ Chrome…)
DENY_TOP = {"web_access", "users", "ngrok", "mcp_server", "gemini-profile", "update", "tools"}
MAX_LIST = 3000


class WebFileError(Exception):
    pass


def roots(settings) -> list[Path]:
    out = [DATA_DIR]
    for key in ("output_dir", "tvc_root", "music_dir"):
        v = str(settings.get(key) or "").strip()
        if v:
            out.append(Path(v).expanduser())
    seen, res = set(), []
    for r in out:
        try:
            r = r.resolve()
        except OSError:
            continue
        if str(r).lower() not in seen:
            seen.add(str(r).lower())
            res.append(r)
    return res


def kind_of(path: Path) -> str:
    ext = path.suffix.lower()
    return next((k for k, v in EXTS.items() if ext in v), "other")


def _space_ok(rel: tuple[str, ...], sp: str) -> bool:
    idx = [i for i, p in enumerate(rel) if p.lower() == users.USERS_DIR]
    if not sp:
        return not idx
    return bool(idx) and all(i + 1 < len(rel) and rel[i + 1].lower() == sp.lower() for i in idx)


def _under(target: Path, sp: str, settings) -> Path | None:
    """Thư mục gốc chứa target mà không gian sp được phép (None = không)."""
    for root in roots(settings):
        if not target.is_relative_to(root):
            continue
        rel = target.relative_to(root).parts
        if root == DATA_DIR.resolve() and rel and rel[0].lower() in DENY_TOP:
            continue
        if any(DENY_NAME.search(p) or "profile" in p.lower() or p.startswith(".") for p in rel):
            continue
        if not _space_ok(rel, sp):
            continue
        return root
    return None


def check(path, settings, want: str = "any") -> Path:
    """Đường dẫn hợp lệ cho người đang đăng nhập (users.space()) → Path đã resolve; không → WebFileError.
    want = "file" | "dir" | "any"."""
    try:
        target = Path(str(path or "")).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise WebFileError("Không tìm thấy tệp / thư mục") from None
    sp = users.space()
    if target.is_file():
        if want == "dir":
            raise WebFileError("Không phải thư mục")
        if target.suffix.lower() not in ALL_EXTS:
            raise WebFileError(f"Không tải được loại tệp {target.suffix or '(không đuôi)'} qua web")
    elif target.is_dir():
        if want == "file":
            raise WebFileError("Không phải tệp")
    else:
        raise WebFileError("Không tìm thấy tệp / thư mục")
    if _under(target, sp, settings) is None:
        raise WebFileError("Tệp / thư mục này không thuộc không gian của bạn")
    return target


def listing(path, settings) -> dict:
    """Nội dung 1 thư mục (chỉ thư mục con + tệp được phép) cho hộp "Tệp trong thư mục"."""
    d = check(path, settings, "dir")
    sp = users.space()
    dirs, files = [], []
    try:
        items = sorted(d.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        raise WebFileError(f"Không đọc được thư mục: {exc}") from None
    for p in items[:MAX_LIST]:
        name = p.name
        if name.startswith(".") or DENY_NAME.search(name) or "profile" in name.lower():
            continue
        try:
            if p.is_dir():
                if name.lower() == users.USERS_DIR and not sp:
                    continue  # Máy chủ không vào không gian của người khác
                if _under(p.resolve(), sp, settings) is not None or (name.lower() == users.USERS_DIR):
                    dirs.append({"name": name, "path": str(p)})
            elif p.is_file() and p.suffix.lower() in ALL_EXTS:
                st = p.stat()
                files.append({"name": name, "path": str(p), "size": st.st_size, "mtime": int(st.st_mtime),
                              "kind": kind_of(p)})
        except OSError:
            continue
    # tài khoản: thư mục "_users" chỉ là lối đi → hiện thẳng thư mục của mình
    if sp:
        fixed = []
        for x in dirs:
            if x["name"].lower() == users.USERS_DIR:
                own = Path(x["path"]) / sp
                if own.is_dir():
                    fixed.append({"name": f"{x['name']}/{sp}", "path": str(own)})
            else:
                fixed.append(x)
        dirs = fixed
    files.sort(key=lambda f: -f["mtime"])
    parent = None
    if d.parent != d and _under(d.parent, sp, settings) is not None:
        parent = str(d.parent)
    return {"path": str(d), "name": d.name, "parent": parent, "dirs": dirs, "files": files,
            "more": len(items) > MAX_LIST}


def offers(paths: list[tuple[str, str]], settings) -> tuple[list[dict], str]:
    """Lệnh vừa "mở" các đường dẫn (open_path / reveal) → việc trình duyệt cần làm: tải tệp / mở hộp thư mục.
    Trả (danh sách, lỗi đầu tiên nếu có)."""
    out, err = [], ""
    for how, raw in paths:
        try:
            p = Path(raw).expanduser()
            if p.is_file():
                t = check(p, settings, "file")
                out.append({"kind": "file", "path": str(t), "name": t.name, "media": kind_of(t),
                            "reveal": how == "reveal"})
            else:
                t = check(p, settings, "dir")
                out.append({"kind": "dir", "path": str(t), "name": t.name})
        except WebFileError as exc:
            err = err or str(exc)
    return out, err
