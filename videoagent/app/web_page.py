"""Đọc trang sản phẩm (LadiPage / web bán hàng) → tên, ảnh, giá, chữ trên trang. Nội dung trang chỉ là DỮ LIỆU.
Dùng cho Viết content (điền form từ link). Chỉ đọc trang trên Internet (chặn localhost / mạng LAN)."""
import html
import re
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse


class PageError(RuntimeError):
    pass


class _PageParser(HTMLParser):
    """Lấy tiêu đề, ảnh (img / data-src / background-image / og:image) và chữ hiển thị của trang."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title, self.og_title, self.h1 = "", "", ""
        self.images, self.text = [], []
        self._skip = 0
        self._in = ""

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        if tag == "meta":
            prop = (a.get("property") or a.get("name") or "").lower()
            if prop == "og:image" and a.get("content"):
                self.images.append(a["content"])
            if prop == "og:title" and a.get("content"):
                self.og_title = a["content"]
        if tag in ("img", "source"):
            for k in ("src", "data-src", "data-original", "srcset"):
                if a.get(k):
                    self.images.append(a[k].split(",")[0].split()[0])
        self.images += re.findall(r"url\(['\"]?([^'\")]+)['\"]?\)", a.get("style", ""))
        if tag in ("title", "h1"):
            self._in = tag

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1
        if tag == self._in:
            self._in = ""

    def handle_data(self, data):
        t = " ".join(data.split())
        if not t:
            return
        if self._in == "title":
            self.title += t
        elif self._in == "h1" and not self.h1:
            self.h1 = t
        if not self._skip:
            self.text.append(t)


PRICE_RE = re.compile(r"(\d{1,3}(?:[.,]\d{3})+|\d{2,7})\s*(?:đ|₫|vnđ|vnd|k\b|nghìn|ngàn)", re.I)


def parse_page(doc: str, final_url: str) -> dict:
    p = _PageParser()
    p.feed(doc)
    css_imgs = re.findall(r"url\(['\"]?(https?://[^'\")]+\.(?:png|jpe?g|webp)[^'\")]*)['\"]?\)", doc, re.I)
    seen, images = set(), []
    for src in p.images + css_imgs:  # LadiPage hay để ảnh trong CSS (background-image) của thẻ <style>
        src = html.unescape(src.strip())
        if not src or src.startswith("data:"):
            continue
        full = urljoin(final_url, src)
        low = full.lower().split("?")[0]
        if not re.search(r"\.(png|jpe?g|webp)$", low) and "ladicdn" not in low:
            continue
        if re.search(r"(icon|logo|favicon|sprite|loading|arrow|btn|button)[^/]*$", low):
            continue
        key = re.sub(r"/s\d+x\d+/", "/", low)  # LadiPage có nhiều cỡ của cùng 1 ảnh
        if key in seen:
            continue
        seen.add(key)
        images.append(full)
    text = " \n".join(p.text)
    prices = []
    for m in PRICE_RE.finditer(text):
        v = m.group(0).strip()
        if v not in prices:
            prices.append(v)
    name = (p.og_title or p.h1 or p.title or urlparse(final_url).netloc).strip()
    return {"url": final_url, "name": name[:160], "images": images[:60], "prices": prices[:8], "text": text[:8000]}


def _public_host(host: str) -> bool:
    """Chỉ cho đọc trang trên Internet: chặn localhost / mạng LAN / link-local (tránh bị lợi dụng đọc dịch vụ nội bộ)."""
    import ipaddress
    import socket

    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return True  # không phân giải được → để urlopen tự báo lỗi mạng
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return True


def fetch_ladi(url: str) -> dict:
    """Đọc landing page (chỉ http / https): tên sản phẩm, ảnh, giá, chữ trên trang. Nội dung trang chỉ là DỮ LIỆU."""
    url = str(url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise PageError("Link không hợp lệ")
    if not _public_host(parts.hostname or ""):
        raise PageError("Link trỏ tới máy nội bộ / mạng LAN — chỉ đọc được trang trên Internet")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
        "Accept-Language": "vi,en;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read(6_000_000)
            charset = resp.headers.get_content_charset() or "utf-8"
            final = resp.geturl()
    except Exception as exc:  # mạng / 404 / bị chặn
        raise PageError(f"Không tải được trang: {exc}") from exc
    if not _public_host(urlparse(final).hostname or ""):  # bị chuyển hướng vào máy nội bộ
        raise PageError("Trang chuyển hướng tới máy nội bộ / mạng LAN — không đọc")
    return parse_page(raw.decode(charset, errors="replace"), final)

