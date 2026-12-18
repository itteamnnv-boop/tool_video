"""💾 Sao lưu / khôi phục / chép Canvas (Canvas, Grok Canvas) và Workflow thành gói .zip.

Gói .zip:
  manifest.json            {"format": "videoagent-backup", "version": 1, "items": [{"type", "id", "name", "dir"}]}
  items/<i>/board.json     Canvas: bảng (không lịch sử chạy / lịch hẹn) + nodes/… (ảnh, video) + tpl/… + ext/… (tệp ngoài)
  items/<i>/workflow.json  Workflow: cấu hình + files/… (ảnh / video đầu vào đang trỏ tới)
Đường dẫn tuyệt đối trong bảng / workflow được đổi thành "@@VA_HOME@@/…" (thư mục bảng) để khôi phục ở chỗ mới.

Khôi phục luôn tạo MỤC MỚI (mã mới) trong không gian đang dùng — không bao giờ ghi đè. Gói được kiểm trước khi giải:
đúng định dạng, không có đường dẫn thoát ra ngoài, chỉ đuôi tệp media / tài liệu, giới hạn số tệp và dung lượng."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from . import users
from .util import slugify

FORMAT = "videoagent-backup"
VERSION = 1
HOME = "@@VA_HOME@@"
BACKUP_DIR = "_sao_luu"               # trong thư mục video của không gian (tải về qua web được)
KEEP_HOURS = 24                       # gói sao lưu tạm cho web → dọn sau 1 ngày
MAX_ENTRIES = 50_000
MAX_TOTAL = 20 * 1024 ** 3            # tổng dung lượng sau giải nén
MAX_JSON = 20 * 1024 ** 2             # board.json / workflow.json
MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif", ".mp4", ".mov", ".webm", ".m4v", ".mkv",
              ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".srt", ".vtt", ".ass", ".txt", ".md", ".csv",
              ".json", ".html", ".htm", ".pdf", ".docx"}
EXT_EXTS = MEDIA_EXTS - {".json", ".html", ".htm"}  # tệp ngoài được gói kèm (không gói .json cài đặt…)
DENY_NAME = re.compile(r"token|secret|cookie|password|passwd|credential|authtoken|signing|(^|[_\-. ])key([_\-. ]|$)",
                       re.I)
CANVAS_DIRS = ("nodes", "tpl", "ext")
TYPES = ("canvas", "fcanvas", "workflow")
TYPE_NAME = {"canvas": "Canvas", "fcanvas": "Grok Canvas", "workflow": "Workflow"}


class BackupError(Exception):
    pass


def _active() -> tuple:
    from .canvas import ACTIVE

    return ACTIVE


# ---------------------------------------------------------------------- đường dẫn trong bảng / workflow
def _looks_abs(s: str) -> bool:
    return 0 < len(s) < 600 and "\n" not in s and (bool(re.match(r"^[A-Za-z]:[\\/]", s)) or s.startswith("/"))


def _under(p: Path, home: Path) -> str | None:
    """Đường dẫn tương đối (posix) của p trong home, hoặc None."""
    a, b = os.path.normcase(os.path.abspath(p)), os.path.normcase(os.path.abspath(home))
    if a == b or not a.startswith(b.rstrip("\\/") + os.sep):
        return None
    return PurePosixPath(*Path(os.path.relpath(a, b)).parts).as_posix()


def _pack(obj, home: Path | None, extern):
    """Đổi đường dẫn tuyệt đối: trong home → "@@VA_HOME@@/rel"; tệp ngoài (media) → extern(p) trả "@@VA_HOME@@/…"."""
    if isinstance(obj, dict):
        return {k: _pack(v, home, extern) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_pack(v, home, extern) for v in obj]
    if isinstance(obj, str) and _looks_abs(obj):
        p = Path(obj)
        rel = _under(p, home) if home is not None else None
        if rel is not None:
            return f"{HOME}/{rel}"
        try:
            ok = p.is_file() and p.suffix.lower() in EXT_EXTS and not DENY_NAME.search(p.name)
        except OSError:
            ok = False
        if ok:
            return extern(p)
    return obj


def _unpack(obj, home: Path):
    if isinstance(obj, dict):
        return {k: _unpack(v, home) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_unpack(v, home) for v in obj]
    if isinstance(obj, str) and obj.startswith(HOME + "/"):
        parts = [x for x in obj[len(HOME) + 1:].split("/") if x not in ("", ".", "..")]
        return str(home.joinpath(*parts))
    return obj


def _safe_name(name: str, i: int) -> str:
    stem = slugify(Path(name).stem, 40) or "tep"
    return f"{i:03d}_{stem}{Path(name).suffix.lower()}"


# ---------------------------------------------------------------------- ghi gói
class _Writer:
    def __init__(self, dest: Path) -> None:
        self.dest = dest
        self.tmp = dest.with_name(dest.name + ".part")
        self.zf = zipfile.ZipFile(self.tmp, "w", allowZip64=True)
        self.items: list[dict] = []

    def add_file(self, src: Path, arc: str) -> None:
        packed = src.suffix.lower() in {".json", ".txt", ".md", ".srt", ".vtt", ".csv", ".html", ".htm", ".ass"}
        self.zf.write(src, arc, compress_type=zipfile.ZIP_DEFLATED if packed else zipfile.ZIP_STORED)

    def add_json(self, arc: str, data) -> None:
        self.zf.writestr(arc, json.dumps(data, ensure_ascii=False, indent=1), compress_type=zipfile.ZIP_DEFLATED)

    def close(self) -> Path:
        from . import __version__

        self.add_json("manifest.json", {"format": FORMAT, "version": VERSION, "app": __version__,
                                        "created_at": datetime.now().isoformat(timespec="seconds"),
                                        "items": self.items})
        self.zf.close()
        self.tmp.replace(self.dest)
        return self.dest

    def abort(self) -> None:
        try:
            self.zf.close()
        finally:
            self.tmp.unlink(missing_ok=True)


def _strip_results(board: dict) -> None:
    """Chỉ giữ cấu trúc + prompt + ảnh tải lên: bỏ kết quả của các khối tạo nội dung."""
    for n in board.get("nodes") or []:
        if n.get("kind") == "upload":
            continue
        n["files"], n["pick"], n["status"] = [], 0, "idle"
        for k in ("versions", "sig", "sig_own", "made", "done_at", "secs", "error", "out", "pct", "task", "log_at"):
            n.pop(k, None)


def _clean_board(board: dict) -> dict:
    board = json.loads(json.dumps(board))
    board.update(runs=[], run_seq=0)
    for k in ("schedule", "task_of", "task"):
        board.pop(k, None)
    for n in board.get("nodes") or []:
        if n.get("status") in _active():
            n.update(status="idle", pct=0, task="", approval={})
    return board


def _add_canvas(w: _Writer, canvas, kind: str, bid: str, results: bool) -> None:
    src = canvas.dir(bid)
    board = _clean_board(canvas.load(bid))
    if not results:
        _strip_results(board)
    base = f"items/{len(w.items)}"
    ext: dict[str, str] = {}

    def extern(p: Path) -> str:
        key = os.path.normcase(str(p))
        if key not in ext:
            name = _safe_name(p.name, len(ext) + 1)
            w.add_file(p, f"{base}/ext/{name}")
            ext[key] = f"{HOME}/ext/{name}"
        return ext[key]

    board = _pack(board, src, extern)
    if results:  # cả thư mục khối + tệp làm việc của khối Video mẫu
        for sub in ("nodes", "tpl"):
            for f in sorted((src / sub).rglob("*")) if (src / sub).is_dir() else []:
                if f.is_file() and f.suffix.lower() in MEDIA_EXTS:
                    w.add_file(f, f"{base}/{f.relative_to(src).as_posix()}")
    else:  # chỉ tệp bảng còn trỏ tới (ảnh tải lên)
        used: set[str] = set()

        def walk(o):
            if isinstance(o, dict):
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
            elif isinstance(o, str):
                rel = o[len(HOME) + 1:] if o.startswith(HOME + "/") else o
                if rel.split("/", 1)[0] == "nodes" and ".." not in rel.split("/"):
                    used.add(rel)

        walk(board)
        for rel in sorted(used):
            f = src.joinpath(*rel.split("/"))
            if f.is_file() and f.suffix.lower() in MEDIA_EXTS:
                w.add_file(f, f"{base}/{rel}")
    w.add_json(f"{base}/board.json", board)
    w.items.append({"type": kind, "id": bid, "name": board.get("name", ""), "dir": base})


def _add_workflow(w: _Writer, wf_id: str) -> None:
    from .workflow import store

    wf = store.get(wf_id)
    base = f"items/{len(w.items)}"
    ext: dict[str, str] = {}

    def extern(p: Path) -> str:
        key = os.path.normcase(str(p))
        if key not in ext:
            name = _safe_name(p.name, len(ext) + 1)
            w.add_file(p, f"{base}/files/{name}")
            ext[key] = f"{HOME}/{name}"
        return ext[key]

    data = _pack({k: wf.get(k) for k in ("name", "desc", "nodes", "edges")}, None, extern)
    w.add_json(f"{base}/workflow.json", data)
    w.items.append({"type": "workflow", "id": wf_id, "name": wf.get("name", ""), "dir": base})


def build(dest: Path, entries: list[tuple], canvases: dict, results: bool = True) -> Path:
    """entries = [(type, id)] của không gian đang dùng → gói .zip tại dest."""
    if not entries:
        raise BackupError("Không có gì để sao lưu")
    dest.parent.mkdir(parents=True, exist_ok=True)
    w = _Writer(dest)
    try:
        for kind, ref in entries:
            if kind == "workflow":
                _add_workflow(w, ref)
            elif kind in canvases:
                _add_canvas(w, canvases[kind], kind, ref, results)
            else:
                raise BackupError(f"Loại không sao lưu được: {kind}")
        return w.close()
    except BaseException:
        w.abort()
        raise


def all_entries(canvases: dict) -> list[tuple]:
    """Mọi Canvas / Grok Canvas / Workflow của không gian đang dùng."""
    from .workflow import store

    out = [(k, b["id"]) for k, c in canvases.items() for b in c.list()]
    return out + [("workflow", wf["id"]) for wf in store.list_workflows()]


def staging_path(settings, label: str) -> Path:
    """Chỗ để gói tạm (trong thư mục video của không gian → trình duyệt tải về được); dọn gói cũ hơn 1 ngày."""
    folder = Path(settings.output_dir) / BACKUP_DIR
    folder.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - KEEP_HOURS * 3600
    for f in folder.glob("*.zip*"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass
    stem = slugify(label, 40) or "sao-luu"
    if DENY_NAME.search(stem):  # tên trùng từ nhạy cảm (VD "key") → web không cho tải → dùng tên chung
        stem = "sao-luu"
    return folder / f"{stem}_{datetime.now():%Y%m%d_%H%M%S}.zip"


# ---------------------------------------------------------------------- đọc gói
def _open(path) -> tuple[zipfile.ZipFile, dict]:
    path = Path(str(path or ""))
    if not path.is_file() or not zipfile.is_zipfile(path):
        raise BackupError("Tệp không phải bản sao lưu .zip")
    zf = zipfile.ZipFile(path)
    try:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_TOTAL:
            raise BackupError("Bản sao lưu quá lớn")
        try:
            man = json.loads(zf.read("manifest.json"))
        except (KeyError, ValueError):
            raise BackupError("Tệp .zip này không phải bản sao lưu của VideoAgent") from None
        if not isinstance(man, dict) or man.get("format") != FORMAT or not isinstance(man.get("items"), list):
            raise BackupError("Tệp .zip này không phải bản sao lưu của VideoAgent")
        if int(man.get("version") or 0) > VERSION:
            raise BackupError("Bản sao lưu từ phiên bản app mới hơn — cập nhật app rồi khôi phục")
        return zf, man
    except BaseException:
        zf.close()
        raise


def _members(zf: zipfile.ZipFile, base: str, allowed_top: tuple) -> list[tuple[zipfile.ZipInfo, list[str]]]:
    """Tệp của 1 mục trong gói (đã kiểm: không thoát ra ngoài, đúng thư mục con, đúng đuôi)."""
    out = []
    prefix = base.rstrip("/") + "/"
    for info in zf.infolist():
        name = info.filename
        if not name.startswith(prefix) or info.is_dir():
            continue
        rel = name[len(prefix):]
        parts = rel.split("/")
        if len(parts) < 2 or parts[0] not in allowed_top:
            continue
        if rel.startswith("/") or any(p in ("", ".", "..") or ":" in p or "\\" in p for p in parts):
            raise BackupError("Bản sao lưu có đường dẫn không hợp lệ — không khôi phục")
        if PurePosixPath(rel).suffix.lower() not in MEDIA_EXTS:
            continue
        out.append((info, parts))
    return out


def _extract(zf: zipfile.ZipFile, members, dest: Path) -> None:
    root = os.path.normcase(str(dest.resolve()))
    for info, parts in members:
        target = dest.joinpath(*parts)
        if not os.path.normcase(str(target.resolve())).startswith(root + os.sep):
            raise BackupError("Bản sao lưu có đường dẫn không hợp lệ — không khôi phục")
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)


def _read_json(zf: zipfile.ZipFile, arc: str) -> dict:
    try:
        info = zf.getinfo(arc)
    except KeyError:
        raise BackupError("Bản sao lưu thiếu dữ liệu") from None
    if info.file_size > MAX_JSON:
        raise BackupError("Bản sao lưu có dữ liệu quá lớn")
    try:
        data = json.loads(zf.read(info))
    except ValueError:
        raise BackupError("Bản sao lưu hỏng") from None
    if not isinstance(data, dict):
        raise BackupError("Bản sao lưu hỏng")
    return data


def _free_name(name, taken: set) -> str:
    name = (" ".join(str(name or "").split()) or "Khôi phục")[:70]
    return name if name not in taken else f"{name} (khôi phục)"[:80]


def _restore_canvas(zf, item: dict, canvas) -> dict:
    board = _read_json(zf, f"{item['dir']}/board.json")
    nodes = board.get("nodes")
    if not isinstance(nodes, list) or not all(isinstance(n, dict) and isinstance(n.get("id"), str)
                                              and isinstance(n.get("kind"), str) for n in nodes):
        raise BackupError("Bản sao lưu Canvas hỏng")
    for n in nodes:  # gói sửa tay / thiếu trường → vẫn mở được bảng (toạ độ, danh sách tệp, dây nối)
        for k in ("x", "y"):
            if not isinstance(n.get(k), (int, float)):
                n[k] = 0
        for k in ("files", "inputs"):
            if not isinstance(n.get(k), list):
                n[k] = []
        n["files"] = [f for f in n["files"] if isinstance(f, str)]
    name = _free_name(board.get("name"), {b["name"] for b in canvas.list()})
    bid = f"{slugify(name, 30) or 'canvas'}-{uuid.uuid4().hex[:6]}"
    dest = canvas.root / bid
    (dest / "nodes").mkdir(parents=True, exist_ok=False)
    try:
        _extract(zf, _members(zf, item["dir"], CANVAS_DIRS), dest)
        board = _clean_board(_unpack(board, dest))
        board.update(id=bid, name=name, created_at=datetime.now().isoformat(timespec="seconds"))
        canvas._save(board)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return {"type": item["type"], "id": bid, "name": name}


def _restore_workflow(zf, item: dict) -> dict:
    from .workflow import store

    data = _read_json(zf, f"{item['dir']}/workflow.json")
    if not isinstance(data.get("nodes"), list):
        raise BackupError("Bản sao lưu Workflow hỏng")
    name = _free_name(data.get("name"), {w["name"] for w in store.list_workflows()})
    rec = store.save({"name": name, "desc": data.get("desc") or "", "nodes": [], "edges": []})
    home = Path(store.WF_DIR) / "_files" / rec["id"]
    try:
        members = [(info, parts[1:]) for info, parts in _members(zf, item["dir"], ("files",))]
        if members:
            home.mkdir(parents=True, exist_ok=True)
            _extract(zf, members, home)
        rec = store.save({**_unpack(data, home), "id": rec["id"], "name": name})
    except BaseException:
        store.delete(rec["id"])
        shutil.rmtree(home, ignore_errors=True)
        raise
    return {"type": "workflow", "id": rec["id"], "name": name}


def restore(path, canvases: dict, types: set | None = None) -> list[dict]:
    """Khôi phục các mục trong gói vào không gian đang dùng → [{"type", "id", "name"}].
    types: chỉ khôi phục các loại này (tài khoản web không có quyền màn Canvas thì bỏ qua Canvas…)."""
    zf, man = _open(path)
    done = []
    with zf:
        for item in man["items"]:
            if not isinstance(item, dict) or item.get("type") not in TYPES:
                continue
            if types is not None and item["type"] not in types:
                continue
            if not re.fullmatch(r"items/\d{1,6}", str(item.get("dir") or "")):
                raise BackupError("Bản sao lưu hỏng")
            if item["type"] == "workflow":
                done.append(_restore_workflow(zf, item))
            elif item["type"] in canvases:
                done.append(_restore_canvas(zf, item, canvases[item["type"]]))
    if not done:
        raise BackupError("Bản sao lưu không có Canvas / Workflow nào khôi phục được "
                          "(hoặc tài khoản chưa được cấp quyền màn đó)")
    return done


def summary(done: list[dict]) -> str:
    counts: dict[str, int] = {}
    for d in done:
        counts[d["type"]] = counts.get(d["type"], 0) + 1
    return ", ".join(f"{n} {TYPE_NAME[t]}" for t, n in counts.items())


# ---------------------------------------------------------------------- 🗂 chép / chuyển sang không gian khác
def copy_to_space(kind: str, ref: str, target: str, canvases: dict, move: bool = False,
                  running: set | None = None) -> dict:
    """Chép (hoặc chuyển) 1 Canvas / Workflow của không gian đang dùng sang không gian target (gói rồi khôi phục)."""
    if kind not in TYPES or (kind != "workflow" and kind not in canvases):
        raise BackupError("Loại dữ liệu không chép được")
    if move:
        if kind == "workflow":
            busy = ref in (running or set())
        else:
            busy = any(n.get("status") in _active() for n in canvases[kind].load(ref).get("nodes") or [])
        if busy:
            raise BackupError("Đang chạy — dừng trước khi chuyển")
    tmp = Path(tempfile.mkdtemp(prefix="va-copy-"))
    try:
        pack = build(tmp / "x.zip", [(kind, ref)], canvases, results=True)
        with users.as_space(target):
            done = restore(pack, canvases)
        if move:
            if kind == "workflow":
                from .workflow import store

                store.delete(ref)
            else:
                canvases[kind].delete(ref)
        return done[0]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
