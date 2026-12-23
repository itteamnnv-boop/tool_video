"""Grok Imagine (grok.com/imagine): tạo video AI từ prompt bằng trình duyệt đã đăng nhập Grok.

Selector lấy từ giao diện Grok Imagine (10/2026): nút radio "Video", các nút "Aspect Ratio", "Video duration",
"Video resolution" mở menu [role=menuitemradio]; ô nhập là div.ProseMirror. Giao diện đổi thì sửa hằng số bên dưới.
"""
import base64
import re
import time
from pathlib import Path

from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

from .base import LLMError
from ..browser_profiles import profile_session
from .browser_chat import SITES, _launch

IMAGINE_URL = "https://grok.com/imagine"
PROMPT_BOX = "div.ProseMirror[contenteditable='true']"
VIDEO_MODE = "button[role='radio'][aria-label='Video']"
UPLOAD_INPUT_MULTI = "input[type='file'][multiple]"
UPLOAD_INPUT = "input[type='file']"
# ảnh xem trước của file vừa tải lên; file video hiện dạng <video src=blob:>
# khung chat Grok (12/2026): ảnh nhỏ đã tải lên là <img src=https://assets.grok.com/…> trong khối aria-label="Attachments"
PREVIEW_IMG = "img[src^='blob:'], img[src^='data:image'], video[src^='blob:'], [aria-label='Attachments'] img"
OPTION_BUTTONS = {"aspect": "Aspect Ratio", "duration": "Video duration", "resolution": "Video resolution"}
VIDEOS_JS = """() => [...document.querySelectorAll('video')]
  .map(v => ({src: v.currentSrc || v.src || '', dur: isFinite(v.duration) ? v.duration : 0,
              w: Math.round(v.getBoundingClientRect().width)}))
  .filter(v => v.src)"""
# Trang Grok Imagine có sẵn video giới thiệu tính năng (Text Edit, Loop, Precise Edit…) từ media.x.ai, tải dần khi cuộn;
# video bạn tạo nằm ở assets.grok.com/users/<id>/generated/<id>/… — thanh bên còn có ảnh thu nhỏ (~34px) của video cũ.
GENERATED_MARK = "/generated/"
MIN_VIEW_WIDTH = 120
SUBMIT_BUTTON = "button[type='submit'], button[aria-label='Submit'], button[aria-label='Send']"


def _is_generated(video: dict) -> bool:
    """Chỉ nhận video Grok vừa tạo cho tài khoản (không nhận video mẫu / ảnh thu nhỏ ở thanh bên)."""
    return GENERATED_MARK in video["src"] and video.get("w", 0) >= MIN_VIEW_WIDTH
PROGRESS_JS = """() => {
  const m = (document.querySelector('main') || document.body).innerText.match(/(\\d{1,3})\\s?%/);
  return m ? parseInt(m[1], 10) : null;
}"""
FETCH_BLOB_JS = """async src => {
  const bytes = new Uint8Array(await (await fetch(src)).arrayBuffer());
  let out = '';
  for (let i = 0; i < bytes.length; i += 0x8000) out += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(out);
}"""
LOGIN_ERROR = "Chưa đăng nhập Grok hoặc giao diện Grok Imagine đã thay đổi — chọn Grok Browser và bấm 'Đăng nhập'."
CLOSED_ERROR = ("Chrome của Grok bị đóng giữa chừng (tắt app, tắt cửa sổ Chrome hoặc máy ngủ khi đang chờ video). "
                "Grok có thể ĐÃ tạo video: xem grok.com/imagine → All media trước khi chạy lại để khỏi tốn thêm lượt.")


def generate_video(prompt: str, out_path: Path, *, aspect: str = "9:16", duration: str = "15s",
                   resolution: str = "720p", channel: str = "chrome", show_browser: bool = False,
                   images: list[Path] | None = None, log=print, check_cancel=lambda: None, on_progress=None,
                   timeout_s: int = 900) -> None:
    with profile_session("grok") as prof, sync_playwright() as pw:
        try:
            ctx = _launch(pw, channel, visible=show_browser, offscreen=not show_browser, profile=prof)
        except PWError as exc:
            raise LLMError(f"Không mở được trình duyệt '{channel}': {exc}") from exc
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(IMAGINE_URL, wait_until="domcontentloaded", timeout=60_000)
            try:
                page.wait_for_load_state("networkidle", timeout=15_000)
            except PWError:
                pass
            box = page.locator(PROMPT_BOX).first
            try:
                box.wait_for(state="visible", timeout=20_000)
            except PWError as exc:
                raise LLMError(LOGIN_ERROR) from exc
            if any(marker in page.url for marker in SITES["grok"].login_markers):
                raise LLMError(LOGIN_ERROR)
            _ensure_imagine(page, log)  # TRƯỚC khi đính kèm ảnh: bấm sang Imagine sẽ mất ảnh đã đính kèm
            if _visible(page, SIGNED_OUT):  # khung chat khi CHƯA đăng nhập (nút Sign in / Sign up)
                raise LLMError(LOGIN_ERROR)
            chat = _is_chat(page)

            if images:
                _attach_images(page, images, log)
            if chat:  # 12/2026: tài khoản tạo video ngay trong khung chat (lệnh “/” → Video, nút “Video options”)
                log("Grok tạo video trong khung chat (lệnh / → Video)")
                _chat_video_mode(page, box)  # sau khi đính kèm ảnh: đính ảnh có thể làm Grok đổi chip sang Image
                for key, value in (("aspect", aspect), ("resolution", resolution), ("duration", duration)):
                    if value and not _chat_option(page, CHAT_OPTIONS[key], value):
                        log(f"Không đặt được {CHAT_OPTIONS[key]} = {value} trên Grok — dùng mặc định của Grok", "warn")
            else:
                _select_video_mode(page)  # chọn sau khi tải ảnh: tải ảnh có thể làm Grok đổi chế độ
                for key, value in (("aspect", aspect), ("duration", duration), ("resolution", resolution)):
                    if value and not _choose_option(page, OPTION_BUTTONS[key], value):
                        log(f"Không đặt được {OPTION_BUTTONS[key]} = {value} trên Grok — dùng mặc định của Grok", "warn")

            before = {v["src"] for v in page.evaluate(VIDEOS_JS)}
            box.click()
            page.keyboard.press("Control+End")  # khung chat: con trỏ sau chip Video / ảnh đính kèm
            type_multiline(page, prompt)
            page.wait_for_timeout(400)
            page.keyboard.press("Enter")
            _ensure_submitted(page, box, prompt)
            log("Đã gửi prompt — Grok Imagine đang tạo video…")
            # trang Imagine có video mẫu → chỉ nhận video /generated/; khung chat (tạo ngay trong chat) → video mới đủ lớn
            accept = _is_generated if "/imagine" in page.url else (lambda v: v.get("w", 0) >= MIN_VIEW_WIDTH)
            src = _wait_for_video(page, before, timeout_s, check_cancel, on_progress, accept=accept)
            log(f"Video Grok đã tạo: …{src.split('/generated/')[-1][:60]}")
            data = _download(ctx, page, src)
            if len(data) < 20_000:
                raise LLMError("File video tải về từ Grok không hợp lệ")
            Path(out_path).write_bytes(data)
        except PWError as exc:  # tắt app / tắt cửa sổ Chrome / máy ngủ khi đang chờ → lỗi kỹ thuật khó hiểu
            if "has been closed" in str(exc):
                raise LLMError(CLOSED_ERROR) from exc
            raise
        finally:
            try:
                ctx.close()
            except PWError:
                pass


def type_multiline(page, text: str) -> None:
    """Gõ prompt nhiều dòng: Shift+Enter để xuống dòng trong ô soạn (Enter thường sẽ gửi đi)."""
    for i, line in enumerate(text.split("\n")):
        if i:
            page.keyboard.press("Shift+Enter")
        if line:
            page.keyboard.insert_text(line)


def _attach_images(page, images: list[Path], log) -> None:
    """Tải ảnh tham chiếu lên ô đính kèm, chờ ảnh hiện trong ô soạn prompt và tải lên xong.
    Ô nhận nhiều file → gửi một lần; ô chỉ nhận 1 file → tải LẦN LƯỢT từng ảnh (không bỏ bớt ảnh)."""
    from .uploads import wait_uploads

    multi = page.locator(UPLOAD_INPUT_MULTI).first
    if not multi.count() and not page.locator(UPLOAD_INPUT).first.count():
        raise LLMError("Không tìm thấy ô tải ảnh trên Grok Imagine")
    before = page.locator(PREVIEW_IMG).count()
    log(f"Đang tải {len(images)} ảnh tham chiếu lên Grok…")
    batches = [images] if multi.count() else [[p] for p in images]
    sent = 0
    for batch in batches:
        file_input = page.locator(UPLOAD_INPUT_MULTI if multi.count() else UPLOAD_INPUT).first  # ô có thể bị vẽ lại
        file_input.set_input_files([str(p) for p in batch])
        sent += len(batch)
        deadline = time.time() + 60
        while time.time() < deadline and page.locator(PREVIEW_IMG).count() < before + sent:
            page.wait_for_timeout(700)
        page.wait_for_timeout(800)
        wait_uploads(page, log)  # chờ upload xong hẳn (hết vòng xoay trên ảnh) rồi mới tải ảnh tiếp / gửi prompt
    shown = page.locator(PREVIEW_IMG).count() - before
    if shown <= 0:  # không ảnh nào vào ô soạn → thử cách khác (ô tải khác / nút ＋), vẫn không được thì dừng
        from .uploads import attach_files

        log("Chưa thấy ảnh nào trong ô soạn Grok — thử đính kèm lại", "warn")
        shown = attach_files(page, images, log)
        if not shown:
            raise LLMError("Không đính kèm được ảnh lên Grok (ảnh không hiện trong ô soạn) — chưa gửi prompt. "
                           "Bật “Hiện Chrome” để xem rồi thử lại.")
    if shown < len(images):
        log(f"Grok chỉ hiện {max(shown, 0)}/{len(images)} ảnh đính kèm — kiểm tra giới hạn số ảnh của Grok", "warn")
    else:
        log(f"Đã đính kèm đủ {len(images)} ảnh lên Grok")


MODE_WAIT_S = 15
# nút chế độ Video: radio (10/2026) → tab → nút chữ "Video" (Grok hay đổi kiểu nút)
VIDEO_MODE_ALT = ("[role='radio'][aria-label='Video' i]", "[role='tab'][aria-label='Video' i]",
                  "button[aria-label='Video' i]", "[role='radio']:text-is('Video')", "[role='tab']:text-is('Video')",
                  "button:text-is('Video')")
MODE_MENU = ("button[aria-label*='mode' i]", "button:text-is('Image')")
MENU_VIDEO = "[role='menuitemradio']:has-text('Video'), [role='menuitem']:has-text('Video'), [role='option']:has-text('Video')"
BLOCKED = re.compile(r"(upgrade|supergrok|premium|subscribe|rate limit|limit reached|nâng cấp|hết lượt)", re.I)
BUTTONS_JS = """() => [...document.querySelectorAll('button,[role=radio],[role=tab]')]
  .filter(b => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
  .map(b => (b.getAttribute('aria-label') || b.innerText || '').trim().split('\\n')[0].slice(0, 30))
  .filter(Boolean).slice(0, 40)"""


# banner cookie (profile mới) có thể che nút → đóng (từ chối / bỏ qua, KHÔNG tự đồng ý thay người dùng)
COOKIE_DISMISS = ("button[aria-label='Dismiss cookie notice' i]", "button:text-is('Reject All')")
# 12/2026: có tài khoản mở grok.com/imagine ra KHUNG CHAT (nút "Image options", "Model: …") → bấm mục Imagine ở thanh bên
IMAGINE_LINK = ("a[href$='/imagine']", "a[href*='/imagine?']", "nav a:has-text('Imagine')", "[role='link']:text-is('Imagine')",
                "button:text-is('Imagine')")
IMAGE_OPTIONS = "button[aria-label='Image options' i]"
# khung chat 12/2026 (đã dò trên tài khoản thật): gõ “/” → danh sách lệnh [role=option] có “Video · Create videos” → chip
# [data-composer-chip] “Video” + nút “Video options” → menu Aspect ratio / Resolution / Duration → menuitemradio giá trị
CHAT_MARK = "button[aria-label^='Model:']"
SIGNED_OUT = "a:text-is('Sign in'), a:text-is('Sign up')"
CHAT_VIDEO_OPTIONS = "button[aria-label='Video options' i]"
CHAT_OPTIONS = {"aspect": "Aspect ratio", "resolution": "Resolution", "duration": "Duration"}
CHIPS_JS = "() => [...document.querySelectorAll('[data-composer-chip]')].map(c => (c.innerText || '').trim())"
SLASH_ITEMS_JS = """() => [...document.querySelectorAll('[role=option]')]
  .map(o => (o.innerText || '').trim().split('\\n')[0]).filter(Boolean).slice(0, 20)"""


def _chat_video_mode(page, box) -> None:
    """Khung chat: chip đang là Video → giữ; không thì gõ “/” trong ô soạn, chọn lệnh “Video” → chip Video."""
    if "Video" in page.evaluate(CHIPS_JS) and _visible(page, CHAT_VIDEO_OPTIONS):
        return
    items: list[str] = []
    for _ in range(2):
        box.click()
        page.keyboard.press("Control+End")
        page.keyboard.type("/")
        try:
            # chữ của mục dính liền “VideoCreate videos” → không dùng \b; chỉ chặn chữ thường ngay sau (“Videos…”)
            opt = page.locator("[role='option']").filter(has_text=re.compile(r"^\s*Video(?![a-z])")).first
            opt.wait_for(state="visible", timeout=6000)
            opt.click()
        except PWError:
            items = page.evaluate(SLASH_ITEMS_JS)
            page.keyboard.press("Escape")
            page.keyboard.press("Backspace")  # xoá dấu “/” vừa gõ
            continue
        for _ in range(10):
            page.wait_for_timeout(300)
            if "Video" in page.evaluate(CHIPS_JS):
                return
    raise LLMError("Không bật được chế độ Video trong khung chat Grok (gõ “/” → Video). Lệnh đang thấy: "
                   f"{', '.join(items) or 'không có'} — gửi dòng này để sửa; bật “Hiện cửa sổ Chrome” để xem")


def _chat_option(page, label: str, value: str) -> bool:
    """Khung chat: “Video options” → mục label (VD “Duration 10s”) → chọn giá trị trong menu con.
    Menu của Grok có lúc mở chậm (chạy thật 12/2026: lỡ Duration 6s → ra video 10s) → thử lại 1 lần."""
    btn = page.locator(CHAT_VIDEO_OPTIONS).first
    for attempt in range(2):
        try:
            if not btn.count():
                return False
            if attempt:
                page.wait_for_timeout(800)
            btn.click(timeout=5000)
            item = page.locator("[role='menu'] [role='menuitem']").filter(has_text=re.compile(rf"^\s*{re.escape(label)}", re.I)).first
            item.wait_for(state="visible", timeout=6000)
            current = " ".join((item.inner_text() or "").split()[len(label.split()):])
            if current == value:
                return True
            item.click(timeout=5000)
            radio = page.locator("[role='menuitemradio']").filter(has_text=re.compile(rf"^\s*{re.escape(value)}\s*$")).first
            radio.wait_for(state="visible", timeout=6000)
            radio.click(timeout=5000)
            page.wait_for_timeout(400)
            return True
        except PWError:
            pass
        finally:
            for _ in range(2):  # đóng menu (con) còn mở
                if page.locator("[role='menu']").count():
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(200)
    return False


def _visible(page, sel: str) -> bool:
    try:
        loc = page.locator(sel).first
        return bool(loc.count()) and loc.is_visible()
    except PWError:
        return False


def _dismiss_cookies(page) -> None:
    for sel in COOKIE_DISMISS:
        if _visible(page, sel):
            try:
                page.locator(sel).first.click(timeout=3000)
                page.wait_for_timeout(500)
                return
            except PWError:
                pass


def _has_video_controls(page) -> bool:
    return any(_visible(page, sel) for sel in (VIDEO_MODE, *VIDEO_MODE_ALT,
                                               f"button[aria-label='{OPTION_BUTTONS['duration']}']"))


def _is_chat(page) -> bool:
    """Khung chat grok.com (không phải trang Imagine): có nút chọn model “Model: …” và không có nút Video kiểu Imagine."""
    return "/imagine" not in page.url and _visible(page, CHAT_MARK) and not _has_video_controls(page)


def _ensure_imagine(page, log, wait_s: int = 10) -> None:
    """Đảm bảo đang ở trang Grok Imagine (có nút Video / thời lượng video). Grok mở khung chat thay vì Imagine →
    bấm mục “Imagine” ở thanh bên nếu có; tài khoản tạo video ngay trong chat (không có mục Imagine) → để nguyên."""
    _dismiss_cookies(page)
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if _has_video_controls(page):
            return
        if _is_chat(page) and not any(_visible(page, s) for s in IMAGINE_LINK):
            return  # khung chat, không có mục Imagine → tạo video trong chat
        page.wait_for_timeout(1000)
    for sel in IMAGINE_LINK:
        if _visible(page, sel):
            log("Grok mở khung chat thay vì Imagine — chuyển sang mục Imagine", "warn")
            try:
                page.locator(sel).first.click(timeout=4000)
                page.locator(PROMPT_BOX).first.wait_for(state="visible", timeout=20_000)
                page.wait_for_timeout(1500)
                _dismiss_cookies(page)
            except PWError:
                pass
            return


# mục “Video” trong bảng Image options của khung chat: chưa biết kiểu nút → nhận mọi kiểu có chữ đúng “Video”
OPTION_VIDEO = re.compile(r"^\s*(Video|Tạo video)\b", re.I)
OPTION_KINDS = ("[role='menuitemradio']", "[role='menuitemcheckbox']", "[role='menuitem']", "[role='option']",
                "[role='radio']", "[role='tab']", "[role='switch']", "button", "label")
POPUP = "[role='menu'], [role='dialog'], [role='listbox'], [data-radix-popper-content-wrapper], [data-side][data-open]"
POPUP_ITEMS_JS = """sel => [...document.querySelectorAll(sel)].flatMap(p => [...p.querySelectorAll(
  "button,[role^=menuitem],[role=option],[role=radio],[role=tab],[role=switch],label")])
  .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
  .map(e => (e.getAttribute('aria-label') || e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40))
  .filter(Boolean).slice(0, 30)"""


def _video_from_options(page, items: list) -> bool:
    """Khung chat Grok: bấm “Image options” → chọn mục Video (mọi kiểu nút). Không thấy → ghi các mục để báo lỗi."""
    try:
        page.locator(IMAGE_OPTIONS).first.click(timeout=3000)
        page.wait_for_timeout(1200)
        scopes = [page.locator(POPUP)] if page.locator(POPUP).count() else []
        for scope in [*scopes, page.locator("body")]:
            for kind in OPTION_KINDS:
                cand = scope.locator(kind).filter(has_text=OPTION_VIDEO)
                for i in range(min(cand.count(), 5)):
                    el = cand.nth(i)
                    if el.is_visible() and not el.evaluate("e => !!e.closest('nav, aside')"):
                        if not _is_on(el):
                            el.click(timeout=3000)
                            page.wait_for_timeout(800)
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(400)
                        return True
        items.extend(page.evaluate(POPUP_ITEMS_JS, POPUP))
    except PWError:
        pass
    page.keyboard.press("Escape")
    return False


def _is_on(el) -> bool:
    flags = (el.get_attribute("aria-checked") or "") + (el.get_attribute("aria-selected") or "") \
        + (el.get_attribute("aria-pressed") or "")
    return "true" in flags or (el.get_attribute("data-state") or "") in ("on", "active", "checked")


def _select_video_mode(page) -> None:
    """Bật chế độ Video của Grok Imagine — chờ nút hiện, thử nhiều kiểu nút; không còn nút chọn mà đã có ô "Video duration"
    (trang chỉ còn video) → coi như đang ở chế độ video."""
    deadline = time.time() + MODE_WAIT_S
    while True:
        for sel in (VIDEO_MODE, *VIDEO_MODE_ALT):
            btn = page.locator(sel).first
            try:
                if btn.count() and btn.is_visible():
                    if not _is_on(btn):
                        btn.click(timeout=3000)
                        page.wait_for_timeout(800)
                    return
            except PWError:
                continue
        try:
            if page.locator(f"button[aria-label='{OPTION_BUTTONS['duration']}']").first.count():
                return  # đã ở chế độ video (có ô thời lượng video)
        except PWError:
            pass
        if time.time() >= deadline:
            break
        page.wait_for_timeout(1000)
    for sel in MODE_MENU:  # chế độ nằm trong menu thả xuống ("Image ▾" → Video)
        try:
            menu = page.locator(sel).first
            if menu.count() and menu.is_visible():
                menu.click(timeout=3000)
                item = page.locator(MENU_VIDEO).first
                item.wait_for(state="visible", timeout=3000)
                item.click()
                page.wait_for_timeout(800)
                return
        except PWError:
            page.keyboard.press("Escape")
    options_items: list[str] = []
    if _visible(page, IMAGE_OPTIONS):  # 12/2026: tạo ngay trong khung chat — nút ⚙ “Image options” cạnh ô soạn
        if _video_from_options(page, options_items):
            return
    try:
        text = page.locator("main").first.inner_text(timeout=2000) if page.locator("main").count() else ""
        buttons = page.evaluate(BUTTONS_JS)
    except PWError:
        text, buttons = "", []
    hit = BLOCKED.search(text or "")
    if hit:
        raise LLMError(f"Grok Imagine không cho tạo video lúc này (trang báo “{hit.group(1)}”) — tài khoản Grok này có thể "
                       "hết lượt video hoặc cần gói trả phí; đợi rồi chạy lại, hoặc đổi profile Grok khác")
    if _visible(page, IMAGE_OPTIONS) and not any(_visible(page, s) for s in IMAGINE_LINK):
        raise LLMError("Grok tạo ảnh / video ngay trong khung chat nhưng app chưa thấy lựa chọn Video trong nút "
                       f"“Image options” ({page.url}). Mục trong menu: {', '.join(options_items) or 'không đọc được'} — "
                       "gửi dòng này để sửa; bật “Hiện cửa sổ Chrome” để xem")
    raise LLMError("Không tìm thấy chế độ Video trên Grok Imagine (giao diện Grok có thể đã đổi, hoặc tài khoản chưa "
                   f"được dùng video). Trang: {page.url}. Nút đang thấy: {', '.join(buttons) or 'không có'} — gửi dòng "
                   "này để sửa; bật “Hiện cửa sổ Chrome” để xem")


def _current_value(btn) -> str:
    return btn.inner_text().strip().split("\n")[0].strip()


def _choose_option(page, label: str, value: str) -> bool:
    btn = page.locator(f"button[aria-label='{label}']").first
    try:
        if not btn.count():
            return False
        if _current_value(btn) == value:
            return True
        btn.click()
        items = page.locator("[role='menuitemradio']")
        items.first.wait_for(state="visible", timeout=4_000)
        # Mỗi mục gồm giá trị + mô tả ("9:16" + "Vertical"); textContent dính liền "9:16Vertical"
        # nên so theo dòng đầu của innerText, hoặc tiền tố không theo sau bởi chữ số (tránh 1:1 ~ 1:16).
        pattern = re.compile(rf"^\s*{re.escape(value)}(?!\d)")
        for i in range(items.count()):
            item = items.nth(i)
            if item.inner_text().strip().split("\n")[0].strip() == value or pattern.match(item.text_content() or ""):
                item.click()
                page.wait_for_timeout(400)
                return _current_value(btn) == value
        page.keyboard.press("Escape")
        return False
    except PWError:
        return False


BUSY_TEXT = re.compile(r"(Generating|Đang tạo|Creating|Queued|In queue)", re.I)


def _ensure_submitted(page, box, prompt: str) -> None:
    """Enter có thể không gửi (ô soạn mất focus, đang tải ảnh) → bấm nút gửi MỘT lần.
    Lưu ý: Grok Imagine GIỮ NGUYÊN chữ prompt trong ô soạn sau khi gửi → không dùng "ô soạn còn chữ" để kết luận
    chưa gửi; chỉ bấm lại khi không thấy dấu hiệu nào Grok đã nhận (bấm thừa = tạo thêm 1 video, tốn lượt).
    Không báo lỗi ở đây — bước chờ video phía sau quyết định thành công / hết thời gian."""
    head = " ".join(prompt.split())[:30]
    start_url = page.url
    for _ in range(8):
        page.wait_for_timeout(1000)
        try:
            if page.url != start_url or page.evaluate(PROGRESS_JS) is not None:
                return
            main = page.locator("main").first
            if main.count() and BUSY_TEXT.search(main.inner_text(timeout=2_000)):
                return
            if head not in " ".join(box.inner_text(timeout=2_000).split()):
                return  # ô soạn được xoá (ChatGPT…) → đã gửi
            btn = page.locator(SUBMIT_BUTTON).last
            if btn.count() and not btn.is_enabled():
                return  # nút gửi bị khoá trong lúc đang tạo → đã gửi
        except PWError:
            return  # ô soạn / trang đã đổi (chuyển trang) → đã gửi
    try:
        btn = page.locator(SUBMIT_BUTTON).last
        if btn.count() and btn.is_enabled():
            btn.click()
    except PWError:
        pass


def _wait_for_video(page, before: set, timeout_s: int, check_cancel, on_progress, accept=None) -> str:
    """Chờ video mới xuất hiện và ổn định (không còn % tiến trình) rồi trả về src.
    accept(video) lọc video hợp lệ (vd. Grok: bỏ video mẫu của trang, chỉ nhận video vừa tạo)."""
    deadline = time.time() + timeout_s
    last_pct, stable_src, stable_since = None, "", 0.0
    while time.time() < deadline:
        check_cancel()
        pct = page.evaluate(PROGRESS_JS)
        if pct is not None and pct != last_pct and on_progress:
            on_progress(min(pct, 99))
        last_pct = pct
        fresh = [v for v in page.evaluate(VIDEOS_JS)
                 if v["src"] not in before and v["dur"] >= 1 and (accept is None or accept(v))]
        if fresh:
            src = fresh[-1]["src"]
            if src != stable_src:
                stable_src, stable_since = src, time.time()
            elif (pct is None and time.time() - stable_since > 4) or time.time() - stable_since > 30:
                return src
        page.wait_for_timeout(1000)  # ⚡ nhịp kiểm 1 giây (ngưỡng "video đứng yên" vẫn 4 giây ở trên)
    raise LLMError("Grok Imagine chưa tạo xong video (hết thời gian chờ)")


def _download(ctx, page, src: str) -> bytes:
    """Tải video kết quả: HTTP qua phiên trình duyệt (thử 3 lần — CDN hay ngắt giữa chừng "aborted" khi file vừa tạo xong)
    → dự phòng tải thẳng bằng Python với cookie phiên, tải nối tiếp (Range) khi rớt kết nối."""
    if src.startswith("blob:"):
        return base64.b64decode(page.evaluate(FETCH_BLOB_JS, src))
    last = ""
    for attempt in range(3):
        try:
            resp = ctx.request.get(src, headers={"Referer": "https://grok.com/"}, timeout=180_000)
            if resp.ok:
                return resp.body()
            last = f"HTTP {resp.status}"
            if resp.status < 500 and resp.status != 429:
                break  # 403 / 404: thử lại vô ích → sang cách dự phòng
        except PWError as exc:
            last = str(exc).splitlines()[0][:120]
        page.wait_for_timeout(3000 * (attempt + 1))
    try:
        return _http_download(ctx, page, src)
    except (OSError, ValueError) as exc:
        raise LLMError(f"Không tải được video ({last}; dự phòng: {exc}) — video vẫn nằm trong tài khoản, thử chạy lại sau") \
            from exc


def _http_download(ctx, page, src: str, tries: int = 4) -> bytes:
    import urllib.error
    import urllib.request

    cookies = "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies(src))
    headers = {"Referer": "https://grok.com/", "User-Agent": page.evaluate("navigator.userAgent")}
    if cookies:
        headers["Cookie"] = cookies
    data, err = bytearray(), None  # ⚡ ghép bytearray (bytes += chunk chép lại cả video mỗi MB)
    for _ in range(tries):
        req = urllib.request.Request(src, headers={**headers, **({"Range": f"bytes={len(data)}-"} if data else {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                if data and resp.status != 206:  # máy chủ không hỗ trợ tải nối tiếp → tải lại từ đầu
                    data = bytearray()
                while chunk := resp.read(1 << 20):
                    data += chunk
            return bytes(data)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429:
                raise OSError(str(exc)) from exc  # 403 / 404: thử lại vô ích
            err = exc
            time.sleep(3)
        except (urllib.error.URLError, OSError) as exc:  # rớt giữa chừng → giữ phần đã tải, nối tiếp
            err = exc
            time.sleep(3)
    raise OSError(str(err))
