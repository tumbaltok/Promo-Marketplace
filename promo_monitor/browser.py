"""Shared Playwright Chrome session for JS-rendered marketplaces (Blibli, Lazada)."""
import logging
from typing import Optional

LOGGER = logging.getLogger(__name__)


class PlaywrightSession:
    """Lazily starts one headless Chrome instance and shares it across sources in a scan."""

    def __init__(self, headless: bool = True, channel: str = "chrome"):
        self.headless = headless
        self.channel = channel
        self._playwright = None
        self._browser = None
        self._context = None
        self._failed = False

    def get_page(self):
        """Return a fresh Playwright page, or None if Chrome/Playwright is unavailable."""
        if self._failed:
            return None
        if self._context is None:
            try:
                from playwright.sync_api import sync_playwright

                self._playwright = sync_playwright().start()
                self._browser = self._playwright.chromium.launch(
                    channel=self.channel,
                    headless=self.headless,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                )
                self._context = self._browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
                    ),
                    viewport={"width": 1366, "height": 900},
                    locale="id-ID",
                )
            except Exception as exc:
                LOGGER.warning("Playwright browser startup failed: %s", exc)
                self._failed = True
                self.close()
                return None

        page = self._context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined })")
        return page

    def close(self) -> None:
        for obj in (self._context, self._browser, self._playwright):
            if obj is not None:
                try:
                    if hasattr(obj, "stop"):
                        obj.stop()
                    else:
                        obj.close()
                except Exception:
                    pass
        self._context = None
        self._browser = None
        self._playwright = None

    def __enter__(self) -> "PlaywrightSession":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
