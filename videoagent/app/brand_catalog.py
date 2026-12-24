"""🏷 Danh mục sản phẩm CHUNG của công ty (V282 · điều kiện 5) — nguồn duy nhất cho chữ tên công ty / tên phân bón
đóng lên ảnh & video (app/brand_overlay.py). Chỉ Quản trị thêm / sửa; mọi tài khoản chỉ CHỌN từ đây, không gõ tay tên.

Lưu: DATA_DIR/brand/catalog.json (dùng chung, không theo không gian từng tài khoản) + DATA_DIR/brand/logo.png.
Nhập hàng loạt: tệp .csv (UTF-8) hoặc .xlsx — cột "Tên sản phẩm" (bắt buộc) + "Dòng phụ" (tuỳ chọn: loại phân,
quy cách…); không có tiêu đề thì cột 1 = tên, cột 2 = dòng phụ.
"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

from .paths import DATA_DIR

STORE = DATA_DIR / "brand"
FILE = STORE / "catalog.json"
LOGO = STORE / "logo.png"
MAX_PRODUCTS = 500
MAX_NAME, MAX_LINE = 60, 80
DEFAULT = {"company": "", "logo": "", "products": [], "ai_label_default": True, "ai_label_text": "Có sử dụng AI",
           "updated_at": "", "updated_by": ""}
_lock = threading.RLock()


class CatalogError(ValueError):
    pass


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean(text, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def _slug(text: str) -> str:
    s = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:40] or "san-pham"


def load() -> dict:
    with _lock:
        try:
            data = json.loads(FILE.read_text("utf-8"))
        except (OSError, ValueError):
            data = {}
    out = {**DEFAULT, **(data if isinstance(data, dict) else {})}
    out["products"] = [p for p in out.get("products") or [] if isinstance(p, dict) and p.get("id") and p.get("name")]
    out["logo"] = "logo.png" if LOGO.is_file() else ""
    return out


def public() -> dict:
    """Cho giao diện / khối Canvas (không có gì bí mật)."""
    d = load()
    return {k: d[k] for k in ("company", "logo", "products", "ai_label_default", "ai_label_text", "updated_at",
                              "updated_by")}


def logo_data(px: int = 160) -> str:
    """Logo thu nhỏ dạng data:image/png;base64 — cho giao diện xem trước (logo không phục vụ qua đường dẫn web)."""
    if not LOGO.is_file():
        return ""
    import base64

    from PIL import Image

    try:
        with Image.open(LOGO) as im:
            im = im.convert("RGBA")
            im.thumbnail((px, px))
            buf = io.BytesIO()
            im.save(buf, "PNG")
    except OSError:
        return ""
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def get(pid: str) -> dict | None:
    return next((p for p in load()["products"] if p["id"] == str(pid or "")), None)


def _write(data: dict, by: str) -> dict:
    STORE.mkdir(parents=True, exist_ok=True)
    data = {**data, "updated_at": _now(), "updated_by": by}
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(FILE)
    return public()


def _products(items, keep: list) -> list:
    """Danh sách mới từ giao diện / tệp nhập: giữ id cũ khi trùng tên, bỏ dòng trống / trùng tên."""
    old = {p["name"].lower(): p["id"] for p in keep}
    out, seen, ids = [], set(), {p["id"] for p in keep}
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        name, line = _clean(raw.get("name"), MAX_NAME), _clean(raw.get("line"), MAX_LINE)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        pid = str(raw.get("id") or "") or old.get(name.lower()) or ""
        if not pid or (pid in ids and pid not in {p["id"] for p in keep}):
            base, n = f"sp-{_slug(name)}", 2
            pid = base
            while pid in ids:
                pid, n = f"{base}-{n}", n + 1
        ids.add(pid)
        out.append({"id": pid, "name": name, "line": line})
    if len(out) > MAX_PRODUCTS:
        raise CatalogError(f"Tối đa {MAX_PRODUCTS} sản phẩm")
    return out


def save(data: dict, by: str) -> dict:
    """Quản trị lưu: tên công ty, danh sách sản phẩm, nhãn AI (mặc định bật + chữ nhãn)."""
    with _lock:
        cur = load()
        new = dict(cur)
        if "company" in data:
            new["company"] = _clean(data.get("company"), MAX_LINE)
        if "products" in data:
            new["products"] = _products(data.get("products"), cur["products"])
        if "ai_label_default" in data:
            new["ai_label_default"] = bool(data.get("ai_label_default"))
        if "ai_label_text" in data:
            new["ai_label_text"] = _clean(data.get("ai_label_text"), 40) or DEFAULT["ai_label_text"]
        return _write(new, by)


def set_logo(src: str, by: str) -> dict:
    """Logo công ty (ảnh PNG / JPG / WEBP) — đổi sang PNG, tối đa 1024px; src rỗng = bỏ logo."""
    with _lock:
        if not src:
            LOGO.unlink(missing_ok=True)
            return _write(load(), by)
        path = Path(str(src))
        if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            raise CatalogError("Logo phải là ảnh PNG / JPG / WEBP")
        from PIL import Image

        STORE.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as im:
            im = im.convert("RGBA")
            im.thumbnail((1024, 1024))
            im.save(LOGO, "PNG")
        return _write(load(), by)


# ------------------------------------------------------------------ nhập từ Excel / CSV
def _xlsx_rows(path: Path) -> list[list[str]]:
    """Đọc sheet đầu của .xlsx (không cần openpyxl): chuỗi dùng chung + ô giá trị."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")) for si in root.findall("m:si", ns)]
        sheets = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        if not sheets:
            raise CatalogError("Tệp Excel không có trang tính")
        root = ElementTree.fromstring(z.read(sheets[0]))
    rows = []
    for r in root.iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in r.findall("m:c", ns):
            col = re.match(r"[A-Z]+", c.get("r") or "A")
            idx = 0
            for ch in (col.group(0) if col else "A"):
                idx = idx * 26 + ord(ch) - 64
            v = c.find("m:v", ns)
            if c.get("t") == "s" and v is not None:
                val = shared[int(v.text)] if v.text and int(v.text) < len(shared) else ""
            elif c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
            else:
                val = v.text if v is not None and v.text else ""
            cells[idx - 1] = str(val)
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows


def read_rows(src: str) -> list[dict]:
    path = Path(str(src))
    if not path.is_file():
        raise CatalogError("Không tìm thấy tệp")
    if path.suffix.lower() == ".xlsx":
        rows = _xlsx_rows(path)
    elif path.suffix.lower() in (".csv", ".txt"):
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t") if text.strip() else csv.excel
        rows = [r for r in csv.reader(io.StringIO(text), dialect)]
    else:
        raise CatalogError("Chỉ nhập được tệp .xlsx hoặc .csv")
    rows = [[_clean(c, 200) for c in r] for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return []
    head = [h.lower() for h in rows[0]]
    name_i = next((i for i, h in enumerate(head) if "tên" in h or h in ("name", "ten", "san pham", "sản phẩm")), None)
    line_i = next((i for i, h in enumerate(head) if "phụ" in h or "line" in h or "quy cách" in h or "loại" in h), None)
    if name_i is not None:
        rows = rows[1:]
    else:
        name_i, line_i = 0, 1
    return [{"name": r[name_i] if name_i < len(r) else "", "line": r[line_i] if line_i is not None and line_i < len(r)
             else ""} for r in rows]


def import_file(src: str, by: str, replace: bool = False) -> dict:
    """Nhập sản phẩm từ tệp: thêm vào danh mục (trùng tên thì cập nhật dòng phụ); replace=True thay toàn bộ."""
    rows = read_rows(src)
    if not rows:
        raise CatalogError("Tệp không có dòng sản phẩm nào")
    with _lock:
        cur = load()
        merged = {p["name"].lower(): p for p in ([] if replace else cur["products"])}
        for r in rows:
            name = _clean(r.get("name"), MAX_NAME)
            if name:
                merged[name.lower()] = {**merged.get(name.lower(), {}), "name": name, "line": _clean(r.get("line"), MAX_LINE)}
        res = save({"products": list(merged.values())}, by)
    return {**res, "imported": len(rows)}
