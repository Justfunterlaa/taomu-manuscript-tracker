"""Playwright persistent browser session manager using system Edge/Chrome or Playwright Chromium."""

from __future__ import annotations

import pathlib
import threading
from contextlib import contextmanager
from typing import Iterator

from playwright.sync_api import BrowserContext, Page, sync_playwright

# Playwright uses an exclusive profile lock on user_data_dir; serialize access cleanly.
_BROWSER_LOCK = threading.RLock()


def _channel_candidates(preferred: str) -> list[str | None]:
    pref = (preferred or "auto").lower().strip()
    if pref == "msedge":
        return ["msedge", "chrome", None]
    if pref == "chrome":
        return ["chrome", "msedge", None]
    if pref == "chromium":
        return [None, "msedge", "chrome"]
    # Auto prefers pre-installed Windows Edge, then Chrome, then bundled Playwright Chromium.
    return ["msedge", "chrome", None]


class BrowserSessionManager:
    """Manages an isolated persistent Chromium profile shared across interactive login and polling."""

    def __init__(self, profile_dir: pathlib.Path, preferred_channel: str = "auto") -> None:
        self._profile_dir = profile_dir
        self._preferred_channel = preferred_channel

    def set_preferred_channel(self, channel: str) -> None:
        self._preferred_channel = channel or "auto"

    @contextmanager
    def open_context(self, *, headless: bool = True) -> Iterator[BrowserContext]:
        """Open the persistent browser context cleanly and close it upon exit."""
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        with _BROWSER_LOCK:
            pw = sync_playwright().start()
            context: BrowserContext | None = None
            last_error: Exception | None = None
            try:
                args = [
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                ]
                for channel in _channel_candidates(self._preferred_channel):
                    kwargs: dict = {
                        "user_data_dir": str(self._profile_dir),
                        "headless": headless,
                        "args": args,
                        "viewport": {"width": 1280, "height": 860},
                        "locale": "zh-CN",
                    }
                    if channel is not None:
                        kwargs["channel"] = channel
                    try:
                        context = pw.chromium.launch_persistent_context(**kwargs)
                        break
                    except Exception as exc:
                        last_error = exc
                        continue
                if context is None:
                    raise RuntimeError(
                        "无法启动浏览器运行环境。请确认本机已安装 Microsoft Edge 或 Google Chrome，"
                        f"或执行 playwright install chromium。（详细错误：{last_error}）"
                    )
                yield context
            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception:
                        pass
                try:
                    pw.stop()
                except Exception:
                    pass

    def open_interactive_login(self, start_url: str) -> str:
        """
        Launch a visible browser window so the user can sign in, pass CAPTCHA or 2FA,
        and navigate to their author manuscript list. Returns the final URL before closing.
        """
        final_url = start_url
        with self.open_context(headless=False) as ctx:
            page: Page = ctx.pages[0] if ctx.pages else ctx.new_page()
            if start_url:
                try:
                    page.goto(start_url, wait_until="domcontentloaded", timeout=45_000)
                except Exception:
                    pass

            # Track the latest non-blank URL visited while the user signs in.
            def _remember(p: Page) -> None:
                nonlocal final_url
                try:
                    u = p.url
                    if u and u.startswith(("http://", "https://")):
                        final_url = u
                except Exception:
                    pass

            page.on("framenavigated", lambda _: _remember(page))

            def _on_new_page(new_p: Page) -> None:
                new_p.on("framenavigated", lambda _: _remember(new_p))

            ctx.on("page", _on_new_page)

            # Wait until all visible pages are closed by the user (max 15 minutes).
            while ctx.pages:
                for p in list(ctx.pages):
                    _remember(p)
                try:
                    ctx.pages[0].wait_for_timeout(400)
                except Exception:
                    break
        return final_url
