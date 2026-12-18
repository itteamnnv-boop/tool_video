"""🗂 Không gian riêng từng tài khoản — việc của Quản trị: chuyển video / bộ ảnh / bài đăng từ không gian đang xem sang
không gian khác ("Chuyển cho…": dữ liệu cũ của Máy chủ giao cho 1 tài khoản), dung lượng từng không gian.
Di chuyển nguyên thư mục (không chép đôi), đổi người sở hữu (owner) trong job.json / meta.json / bài đăng."""
import json
import os
import shutil
from pathlib import Path

from . import users


class SpaceError(Exception):
    pass


def _target(name: str) -> str:
    name = str(name or "").strip().lower()
    if name and users.store().get(name) is None:
        raise SpaceError(f"Không có người dùng “{name}”")
    return name


def _move_dir(src: Path, dst: Path) -> None:
    if dst.exists():
        raise SpaceError("Không gian đích đã có mục cùng tên")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))


def _set_owner(file: Path, owner: str) -> None:
    data = json.loads(file.read_text("utf-8"))
    data["owner"] = owner
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


def transfer(kind: str, item_id: str, target: str, settings, posts=None, *, copy: bool = False,
             canvases: dict | None = None, running: set | None = None) -> str:
    """kind: video | images | post | canvas | fcanvas | workflow. Từ không gian đang dùng → target (copy=True: chép,
    giữ bản gốc — chỉ Canvas / Workflow). Trả về tên không gian đích."""
    target = _target(target)
    if target == users.space():
        raise SpaceError("Mục này đã ở không gian đó")
    item_id = str(item_id or "")
    if kind in ("canvas", "fcanvas", "workflow"):  # 💾 gói rồi khôi phục bên kia (đổi đường dẫn, mã mới)
        from . import board_backup

        try:
            board_backup.copy_to_space(kind, item_id, target, canvases or {}, move=not copy, running=running)
        except board_backup.BackupError as exc:
            raise SpaceError(str(exc)) from None
        return target
    if copy:
        raise SpaceError("Chỉ Canvas / Workflow chép được — video, bộ ảnh, bài đăng chỉ chuyển")
    if kind == "video":
        from .library import JOB_FILE, job_path

        src = job_path(settings.output_dir, item_id)
        with users.as_space(target):
            dst = Path(settings.output_dir) / src.name
        _move_dir(src, dst)
        _set_owner(dst / JOB_FILE, target)
    elif kind == "images":
        from .image_library import IMAGES_DIR, META, job_path

        src = job_path(settings.output_dir, item_id)
        with users.as_space(target):
            dst = Path(settings.output_dir) / IMAGES_DIR / src.name
        _move_dir(src, dst)
        _set_owner(dst / META, target)
    elif kind == "post":
        from . import posts as P

        with posts._lock:
            items = posts._load()
            post = next((p for p in items if p["id"] == item_id), None)
            if post is None:
                raise SpaceError("Không tìm thấy bài đăng")
            src_media = Path(P.MEDIA_DIR) / item_id
            with users.as_space(target):
                if src_media.is_dir():
                    _move_dir(src_media, Path(P.MEDIA_DIR) / item_id)
                theirs = posts._load()
                theirs.append({**post, "owner": target})
                posts._save(theirs)
            posts._save([p for p in items if p["id"] != item_id])
    else:
        raise SpaceError("Loại dữ liệu không chuyển được")
    return target


def _size(root: Path, skip_users: bool) -> int:
    total = 0
    for folder, dirs, files in os.walk(root):
        if skip_users and Path(folder) == root and users.USERS_DIR in dirs:
            dirs.remove(users.USERS_DIR)  # Máy chủ: không tính không gian của tài khoản
        for name in files:
            try:
                total += os.path.getsize(os.path.join(folder, name))
            except OSError:
                pass
    return total


def usage(settings) -> dict:
    """{không gian: MB} — thư mục video của từng không gian."""
    base = Path(str(settings.get("output_dir"))).expanduser()
    out = {}
    for sp in users.all_spaces():
        root = base / users.USERS_DIR / sp if sp else base
        out[sp] = round(_size(root, not sp) / 1024 / 1024, 1) if root.is_dir() else 0.0
    return out
