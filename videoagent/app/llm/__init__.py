from .base import LLMError, LLMProvider


# 🧹 model chữ đã bỏ (chỉ giữ ChatGPT / Gemini / Grok / Claude) → cấu hình / khối cũ chạy bằng ChatGPT
LEGACY_TEXT = {"muse_browser", "dola_browser", "doubao_browser", "qwen_browser", "flow_browser", "aistudio_browser"}


def text_model(provider: str) -> str:
    return "chatgpt_browser" if provider in LEGACY_TEXT else provider


def make_provider(provider: str, settings, *, show_browser: bool = False, cli: bool = True) -> LLMProvider | None:
    """Trả về provider AI; None = chế độ offline (kịch bản dựng sẵn, không gọi AI).
    cli=False: luôn dùng trình duyệt (VD Tra cứu web cần model tự tìm trên mạng — CLI chạy chế độ an toàn, tắt web)."""
    from .. import api_mode

    if api_mode.is_api(provider):  # 🔑 đã bỏ model API key → cấu hình cũ chạy bằng bản trình duyệt cùng hãng
        provider = api_mode.browser_equiv(provider)
    provider = text_model(provider)
    if provider.endswith("_browser"):
        from .browser_chat import BrowserChatProvider
        site = provider.removesuffix("_browser")
        browser = BrowserChatProvider(site, channel=settings.get("browser_channel"), show_browser=show_browser)
        from . import cli_chat  # 🧠 Cài đặt → Trình duyệt → Cách gọi model chữ: hãng này chọn CLI → chạy qua CLI

        if cli and site in cli_chat.CLIS and cli_chat.mode(settings, site) == "cli":
            # lỗi CLI → trình duyệt nếu bật llm_cli_fallback; CLI hết lượt / hết credit → LUÔN sang trình duyệt
            return cli_chat.CliChatProvider(site, fallback=browser,
                                            fallback_all=settings.get("llm_cli_fallback", True) is not False)
        return browser
    return None


__all__ = ["LEGACY_TEXT", "LLMError", "LLMProvider", "make_provider", "text_model"]
