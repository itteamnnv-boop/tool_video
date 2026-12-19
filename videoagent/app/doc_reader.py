"""Đọc chữ từ tài liệu người dùng đính kèm (.txt .md .csv .json .docx .srt .vtt) — dùng chung: trợ lý Canvas, nuôi kênh."""
import re
import zipfile
from pathlib import Path

from .pipeline import ref_video as rv

DOC_EXT = {".txt", ".md", ".csv", ".json", ".docx", ".srt", ".vtt"}


class DocError(RuntimeError):
    pass


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


def read_doc(path) -> str:
    p = Path(str(path))
    ext = p.suffix.lower()
    if ext not in DOC_EXT or not p.is_file():
        raise DocError(f"{p.name}: chỉ nhận tài liệu .txt .md .csv .json .docx .srt .vtt")
    if p.stat().st_size > 20 * 1024 * 1024:
        raise DocError(f"{p.name}: file quá lớn (tối đa 20MB)")
    try:
        text = (_docx_text(p) if ext == ".docx" else rv._vtt_text(p) if ext in (".srt", ".vtt")
                else p.read_text("utf-8", errors="replace"))
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise DocError(f"{p.name}: không đọc được nội dung") from exc
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
    if not text:
        raise DocError(f"{p.name}: tài liệu trống")
    return text
