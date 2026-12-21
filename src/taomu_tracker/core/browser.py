"""Playwright persistent browser session manager with redirect stabilization and interactive capture."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import pathlib
import threading
import time
from typing import Iterator

from playwright.sync_api import BrowserContext, Page, sync_playwright

# Playwright locks user_data_dir per profile; serialize browser operations cleanly.
_BROWSER_LOCK = threading.RLock()


@dataclass
class InteractiveLoginResult:
    """Captured URL and passive page snapshots from a user's visible browser login session."""

    final_url: str = ""
    snapshots: list[tuple[str, str]] = field(default_factory=list)


def _channel_candidates(preferred: str) -> list[str | None]:
    pref = (preferred or "auto").lower().strip()
    if pref == "msedge":
        return ["msedge", "chrome", None]
    if pref == "chrome":
        return ["chrome", "msedge", None]
    if pref == "chromium":
        return [None, "msedge", "chrome"]
    return ["msedge", "chrome", None]


def wait_for_stable_page(page: Page, *, max_wait_s: float = 18.0) -> tuple[str, str, str]:
    """
    Wait until SSO/JS redirects settle and return (final_url, page_title, html_content).
    Safely retries transient Playwright 'navigating' or 'Execution context was destroyed' errors.
    """
    deadline = time.monotonic() + max_wait_s
    last_url = ""
    stable_ticks = 0
    last_html = ""
    last_title = ""

    while time.monotonic() < deadline:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=3000)
        except Exception:
            pass

        try:
            cur_url = page.url or ""
            title = page.title() or ""
            html = page.content() or ""
            last_html = html
            last_title = title
            if cur_url and cur_url == last_url and len(html) > 200:
                stable_ticks += 1
                if stable_ticks >= 2:
                    # One brief settle wait for SPA tables/cards to finish hydrating.
                    try:
                        page.wait_for_load_state("networkidle", timeout=3500)
                        cur_url = page.url or cur_url
                        title = page.title() or title
                        html = page.content() or html
                    except Exception:
                        pass
                    return cur_url, title, html
            else:
                stable_ticks = 0
                last_url = cur_url
        except Exception:
            # Page is mid-navigation or context was replaced during redirect; retry cleanly.
            stable_ticks = 0

        try:
            page.wait_for_timeout(600)
        except Exception:
            break

    try:
        return page.url or last_url, page.title() or last_title, page.content() or last_html
    except Exception:
        return last_url, last_title, last_html


def collect_frame_snapshots(page: Page) -> list[tuple[str, str]]:
    """Safely collect (url, html) pairs across main page and accessible frames."""
    docs: list[tuple[str, str]] = []
    for frame in page.frames:
        for _ in range(3):
            try:
                html = frame.content()
                url = frame.url or page.url or ""
                if html and len(html) > 100:
                    docs.append((url, html))
                break
            except Exception:
                try:
                    page.wait_for_timeout(350)
                except Exception:
                    break
    return docs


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

    def open_interactive_login(self, start_url: str) -> InteractiveLoginResult:
        """
        Launch a visible browser window so the user can sign in, pass any verification,
        and open their author manuscript list. Passively snapshots visited pages so closing
        the window immediately syncs the manuscripts the user just viewed.
        """
        final_url = start_url
        snapshots_by_url: dict[str, str] = {}

        with self.open_context(headless=False) as ctx:
            page: Page = ctx.pages[0] if ctx.pages else ctx.new_page()
            if start_url:
                try:
                    page.goto(start_url, wait_until="domcontentloaded", timeout=45_000)
                except Exception:
                    pass

            def _capture_page(p: Page) -> None:
                nonlocal final_url
                try:
                    u = p.url
                    if not u or not u.startswith(("http://", "https://")):
                        return
                    final_url = u
                    html = p.content()
                    if html and len(html) > 300:
                        snapshots_by_url[u] = html
                        if len(snapshots_by_url) > 12:
                            oldest = next(iter(snapshots_by_url))
                            snapshots_by_url.pop(oldest, None)
                except Exception:
                    pass

            tick = 0
            while ctx.pages:
                tick += 1
                if tick % 3 == 0:
                    for p in list(ctx.pages):
                        _capture_page(p)
                try:
                    ctx.pages[0].wait_for_timeout(450)
                except Exception:
                    break

        return InteractiveLoginResult(
            final_url=final_url,
            snapshots=list(snapshots_by_url.items()),
        )
