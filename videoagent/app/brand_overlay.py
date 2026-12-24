"""🏷 Đóng chữ tên sản phẩm / công ty + nhãn “Có sử dụng AI” lên ảnh & video (V282 · điều kiện 5).

Model AI hay viết sai chữ trên hình (tên phân bón, tên công ty) → ảnh / video AI KHÔNG được tự có chữ thương hiệu; chữ
được app đóng lên sau, lấy ĐÚNG từ danh mục chung (app/brand_catalog.py — chỉ Quản trị sửa), không ai gõ tay.

- Ảnh: Pillow vẽ dải chữ (logo + tên sản phẩm + dòng phụ · tên công ty) ở dưới / trên + nhãn AI ở góc.
- Video: vẽ cùng lớp chữ thành 1 ảnh PNG trong suốt đúng cỡ khung hình, ffmpeg phủ lên (âm thanh giữ nguyên).
- Bên gọi (PostStore.brand) luôn đóng từ BẢN GỐC (media/<id>/orig/) → đóng lại không bị chồng 2 lớp chữ.
"""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")
POSITIONS = ("bottom", "top")
FONT_DIRS = (Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu"), Path("/Library/Fonts"))
FONT_REGULAR = ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")
FONT_BOLD = ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf")


class BrandError(ValueError):
    pass


# ------------------------------------------------------------------ nội dung cần đóng (chỉ từ danh mục)
def spec(opts: dict | None) -> dict:
    """Từ lựa chọn của người dùng (id sản phẩm + bật/tắt) → chữ thật lấy từ danh mục. Không nhận tên gõ tay."""
    from . import brand_catalog

    opts = opts or {}
    cat = brand_catalog.load()
    pid = str(opts.get("product_id") or "")
    product = brand_catalog.get(pid) if pid else None
    if pid and product is None:
        raise BrandError("Sản phẩm không còn trong danh mục — chọn lại")
    company = cat["company"] if opts.get("company", True) else ""
    ai = bool(opts.get("ai_label", cat.get("ai_label_default", True)))
    out = {"product_id": product["id"] if product else "", "product": product["name"] if product else "",
           "line": product.get("line", "") if product else "", "company": company,
           "logo": str(brand_catalog.LOGO) if opts.get("logo", True) and brand_catalog.LOGO.is_file() else "",
           "ai_label": ai, "ai_text": cat.get("ai_label_text") or "Có sử dụng AI",
           "position": opts.get("position") if opts.get("position") in POSITIONS else "bottom"}
    if not (out["product"] or out["company"] or out["ai_label"]):
        raise BrandError("Chọn sản phẩm, hoặc bật tên công ty / nhãn AI")
    return out


# ------------------------------------------------------------------ vẽ lớp chữ
def _font(names: tuple, size: int):
    from PIL import ImageFont

    for d in FONT_DIRS:
        for n in names:
            if (d / n).is_file():
                try:
                    return ImageFont.truetype(str(d / n), size)
                except OSError:
                    continue
    return ImageFont.load_default(size)


def _fit(draw, text: str, names: tuple, size: int, width: int):
    """Cỡ chữ lớn nhất ≤ size mà dòng vừa `width` (nhỏ tối đa còn 55%); vẫn dài → cắt bớt + “…”."""
    low = max(10, int(size * 0.55))
    for s in range(size, low - 1, -max(1, size // 20)):
        font = _font(names, s)
        if draw.textlength(text, font=font) <= width:
            return text, font
    font = _font(names, low)
    while len(text) > 1 and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…", font


def layer(width: int, height: int, sp: dict):
    """Ảnh RGBA trong suốt cỡ width×height chứa dải chữ + nhãn AI (dùng chung cho ảnh và video)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    s = min(width, height)
    pad = max(8, round(s * 0.035))
    top = sp["position"] == "top"
    sub = " · ".join(x for x in (sp.get("line"), sp.get("company")) if x)
    if sp.get("product") or sub:
        band = max(48, round(s * (0.17 if sp.get("product") and sub else 0.12)))
        fade = round(band * 0.5)
        # khung dọc (Reels / Story): Facebook che đáy (chú thích, nút) và một ít trên đầu → đẩy chữ vào vùng an toàn
        lift = round(height * (0.05 if top else 0.13)) if height >= 1.5 * width else 0
        shade = Image.new("RGBA", (width, band + fade + lift), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for y in range(band + fade + lift):  # nền tối mờ dần để chữ trắng đọc rõ trên mọi ảnh
            k = y / fade if y < fade else 1.0
            sd.line([(0, y), (width, y)], fill=(0, 0, 0, round(190 * k)))
        if top:
            shade = shade.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        img.alpha_composite(shade, (0, 0 if top else height - band - fade - lift))
        y0 = lift if top else height - band - lift
        x = pad
        if sp.get("logo"):
            try:
                with Image.open(sp["logo"]) as lg:
                    lg = lg.convert("RGBA")
                    lh = round(band * 0.64)
                    lg = lg.resize((max(1, round(lg.width * lh / lg.height)), lh), Image.LANCZOS)
                    lg.thumbnail((round(width * 0.28), lh))
                    img.alpha_composite(lg, (x, y0 + (band - lg.height) // 2))
                    x += lg.width + pad
            except OSError:
                pass
        room = width - x - pad
        lines = []
        if sp.get("product"):
            lines.append(_fit(draw, sp["product"], FONT_BOLD, round(band * (0.38 if sub else 0.5)), room) + ((255, 255, 255, 255),))
        if sub:
            lines.append(_fit(draw, sub, FONT_REGULAR if sp.get("product") else FONT_BOLD,
                              round(band * (0.21 if sp.get("product") else 0.36)), room) + ((255, 226, 140, 255),))
        boxes = [draw.textbbox((0, 0), t, font=f) for t, f, _ in lines]
        gap = round(band * 0.06)
        total = sum(b[3] - b[1] for b in boxes) + gap * (len(lines) - 1)
        y = y0 + (band - total) // 2
        for (t, f, color), b in zip(lines, boxes):
            draw.text((x, y - b[1]), t, font=f, fill=color, stroke_width=max(1, round(f.size / 28)),
                      stroke_fill=(0, 0, 0, 160))
            y += b[3] - b[1] + gap
    if sp.get("ai_label"):
        f = _font(FONT_BOLD, max(12, round(s * 0.028)))
        t = sp.get("ai_text") or "Có sử dụng AI"
        b = draw.textbbox((0, 0), t, font=f)
        px, py = round(f.size * 0.7), round(f.size * 0.4)
        w, h = b[2] - b[0] + 2 * px, b[3] - b[1] + 2 * py
        m = max(6, round(s * 0.025))
        x1 = width - w - m
        y1 = height - h - m if top and (sp.get("product") or sub) else m  # dải chữ ở trên → nhãn AI xuống góc dưới
        draw.rounded_rectangle((x1, y1, x1 + w, y1 + h), radius=h // 2, fill=(0, 0, 0, 150),
                               outline=(255, 255, 255, 110), width=max(1, f.size // 14))
        draw.text((x1 + px - b[0], y1 + py - b[1]), t, font=f, fill=(255, 255, 255, 240))
    return img


# ------------------------------------------------------------------ ảnh
def stamp_image(src: Path, dst: Path, sp: dict) -> None:
    from PIL import Image, ImageOps

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)  # ảnh điện thoại xoay theo EXIF → đóng chữ đúng chiều đang xem
        base = im.convert("RGBA")
    base.alpha_composite(layer(base.width, base.height, sp))
    ext = dst.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        base.convert("RGB").save(dst, "JPEG", quality=93, optimize=True)
    elif ext == ".webp":
        base.save(dst, "WEBP", quality=93)
    else:
        base.save(dst, "PNG", optimize=True)


# ------------------------------------------------------------------ video
def _display_size(src: Path) -> tuple[int, int]:
    """Cỡ khung hình lúc phát (video điện thoại quay dọc có cờ xoay 90° → đổi chiều rộng / cao)."""
    from . import ffmpeg

    w, h = ffmpeg.video_size(src)
    info = ffmpeg._probe(src)
    m = re.search(r"rotation of (-?\d+(?:\.\d+)?)", info) or re.search(r"rotate\s*:\s*(-?\d+)", info)
    if m and round(abs(float(m.group(1)))) % 180 == 90:
        w, h = h, w
    return w, h


def stamp_video(src: Path, dst: Path, sp: dict) -> None:
    from . import ffmpeg

    w, h = _display_size(src)
    tmpdir = Path(tempfile.mkdtemp(prefix="va_brand_"))
    try:
        png = tmpdir / "layer.png"
        layer(w, h, sp).save(png, "PNG")
        out = tmpdir / f"out{dst.suffix.lower()}"
        ffmpeg.run(["-i", src, "-i", png, "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[v]",
                    "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out])
        shutil.move(str(out), str(dst))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def stamp(src: Path, dst: Path, sp: dict) -> None:
    ext = Path(src).suffix.lower()
    if ext in IMAGE_EXT:
        return stamp_image(Path(src), Path(dst), sp)
    if ext in VIDEO_EXT:
        if ext == ".webm":
            raise BrandError("Video .webm chưa hỗ trợ chèn chữ — đổi sang .mp4")
        return stamp_video(Path(src), Path(dst), sp)
    raise BrandError(f"Không chèn chữ được lên tệp {Path(src).name}")
