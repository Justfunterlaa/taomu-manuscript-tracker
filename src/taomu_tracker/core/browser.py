"""Playwright persistent browser session manager with encrypted session-cookie persistence,
true off-screen/minimized background polling, redirect stabilization, and live interactive sync.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import os
import pathlib
import sys
import threading
import time
from typing import Any, Callable, Iterator
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, Page, sync_playwright

from .crypto import SecretVault

# Playwright locks user_data_dir per profile; serialize browser operations cleanly.
_BROWSER_LOCK = threading.RLock()

_MAX_STORAGE_BYTES_PER_ORIGIN = 512 * 1024
_MAX_STORAGE_ORIGINS = 24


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
        return [None, "chrome", "msedge"]
    # macOS users overwhelmingly have Chrome; Windows always ships with Edge.
    if sys.platform == "darwin":
        return ["chrome", "msedge", None]
    return ["msedge", "chrome", None]


def sanitize_cookie_for_add(cookie: dict[str, Any], *, now: float | None = None) -> dict[str, Any] | None:
    """Convert a Playwright cookie dict into a clean payload accepted by context.add_cookies()."""
    name = str(cookie.get("name") or "").strip()
    domain = str(cookie.get("domain") or "").strip()
    if not name or not domain:
        return None

    now_ts = time.time() if now is None else now
    exp = cookie.get("expires")
    is_persistent = isinstance(exp, (int, float)) and exp > 0
    if is_persistent and exp < now_ts:
        return None

    item: dict[str, Any] = {
        "name": name,
        "value": str(cookie.get("value") or ""),
        "domain": domain,
        "path": str(cookie.get("path") or "/"),
        "httpOnly": bool(cookie.get("httpOnly", False)),
        "secure": bool(cookie.get("secure", False)),
    }
    same_site = cookie.get("sameSite")
    if same_site in ("Strict", "Lax", "None"):
        if same_site == "None" and not item["secure"]:
            item["secure"] = True
        item["sameSite"] = same_site
    # Omit `expires` for Session Cookies (expires <= 0) so Chromium stores them as active session cookies.
    if is_persistent:
        item["expires"] = float(exp)
    return item


def wait_for_stable_page(page: Page, *, max_wait_s: float = 24.0) -> tuple[str, str, str]:
    """
    Wait until SSO/OIDC/JS redirects and loading spinners settle, then return (url, title, html).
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
            title = (page.title() or "").strip()
            html = page.content() or ""
            last_html = html
            last_title = title

            # Detect intermediate SSO / OIDC / SPA loading screens that are still silently bouncing
            low_title = title.lower()
            low_url = cur_url.lower()
            low_html = html.lower()
            has_password = 'type="password"' in low_html or "type='password'" in low_html
            is_oidc_bounce = (
                not has_password
                and "request rejected" not in low_title
                and any(
                    tok in low_url
                    for tok in (
                        "autosignin=y",
                        "/protocol/openid-connect/auth",
                        "auth.submission.researchexchange.com",
                        "scienceconnect.io",
                        "/oauth/authorize",
                        "saml",
                    )
                )
            )
            is_loading = (
                low_title in ("", "loading...", "loading", "redirecting...", "please wait...", "signing in...")
                or is_oidc_bounce
            )
            if is_loading:
                stable_ticks = 0
                last_url = cur_url
            elif cur_url and cur_url == last_url and len(html) > 200:
                stable_ticks += 1
                if stable_ticks >= 2:
                    try:
                        page.wait_for_load_state("networkidle", timeout=3500)
                        cur_url = page.url or cur_url
                        title = (page.title() or title).strip()
                        html = page.content() or html
                    except Exception:
                        pass
                    return cur_url, title, html
            else:
                stable_ticks = 0
                last_url = cur_url
        except Exception:
            stable_ticks = 0

        try:
            page.wait_for_timeout(650)
        except Exception:
            break

    try:
        return page.url or last_url, (page.title() or last_title).strip(), page.content() or last_html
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


def _set_window_state(context: BrowserContext, state: str) -> None:
    """Use CDP to reliably minimize or restore the Chromium window on Windows and macOS."""
    try:
        page = context.pages[0] if context.pages else context.new_page()
        cdp = context.new_cdp_session(page)
        win = cdp.send("Browser.getWindowForTarget")
        bounds: dict[str, Any] = {"windowState": state}
        if state == "normal":
            bounds.update({"left": 120, "top": 70, "width": 1280, "height": 860})
        cdp.send("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": bounds})
    except Exception:
        pass


class BrowserSessionManager:
    """
    Manages an isolated persistent Chromium profile shared across interactive login and polling,
    augmented with an AES-256-GCM encrypted session-cookie & sessionStorage vault so non-persistent
    SSO session cookies (e.g., Keycloak KEYCLOAK_IDENTITY, ScholarOne JSESSIONID) survive browser
    closures and app restarts.
    """

    def __init__(
        self,
        profile_dir: pathlib.Path,
        preferred_channel: str = "auto",
        vault: SecretVault | None = None,
    ) -> None:
        self._profile_dir = profile_dir
        self._preferred_channel = preferred_channel
        self._vault = vault
        self._active_channel: str | None = None
        self._interactive_active = False
        self._live_scan_event = threading.Event()

    @property
    def is_interactive_open(self) -> bool:
        return self._interactive_active

    def trigger_live_scan(self) -> None:
        """Ask an already-open interactive login browser to immediately capture and emit snapshots."""
        self._live_scan_event.set()

    def set_preferred_channel(self, channel: str) -> None:
        self._preferred_channel = channel or "auto"

    # ───────────────────────── Encrypted Session Vault ─────────────────────────

    def _session_file(self, channel: str | None) -> pathlib.Path:
        return self._profile_dir / f"session_vault_{channel or 'chromium'}.enc"

    def _load_session_state(self, channel: str | None) -> dict[str, Any]:
        if self._vault is None:
            return {"cookies": [], "session_storage": {}}
        path = self._session_file(channel)
        if not path.exists():
            return {"cookies": [], "session_storage": {}}
        try:
            raw = self._vault.decrypt_str(path.read_text(encoding="utf-8"))
            data = json.loads(raw) if raw else {}
            if not isinstance(data, dict):
                return {"cookies": [], "session_storage": {}}
            cookies = data.get("cookies") if isinstance(data.get("cookies"), list) else []
            sstore = data.get("session_storage") if isinstance(data.get("session_storage"), dict) else {}
            return {"cookies": cookies, "session_storage": sstore}
        except Exception:
            return {"cookies": [], "session_storage": {}}

    def _write_session_state(self, channel: str | None, state: dict[str, Any]) -> None:
        if self._vault is None:
            return
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        path = self._session_file(channel)
        payload = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        token = self._vault.encrypt_str(payload)
        tmp = path.with_suffix(".enc.tmp")
        tmp.write_text(token, encoding="utf-8")
        if sys.platform != "win32":
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        tmp.replace(path)

    def restore_context_session(self, context: BrowserContext, channel: str | None = None) -> int:
        """
        Restore encrypted Session Cookies (which Chromium deletes on exit) and OIDC sessionStorage
        into a freshly launched BrowserContext before navigating to any portal URL.
        """
        chan = self._active_channel if channel is None else channel
        state = self._load_session_state(chan)
        saved_cookies: list[dict[str, Any]] = state.get("cookies", [])
        saved_storage: dict[str, dict[str, str]] = state.get("session_storage", {})

        restored = 0
        if saved_cookies:
            now_ts = time.time()
            try:
                existing_keys = {
                    (str(c.get("domain") or ""), str(c.get("path") or "/"), str(c.get("name") or ""))
                    for c in context.cookies()
                }
            except Exception:
                existing_keys = set()

            to_add: list[dict[str, Any]] = []
            for raw_c in saved_cookies:
                if not isinstance(raw_c, dict):
                    continue
                sanitized = sanitize_cookie_for_add(raw_c, now=now_ts)
                if sanitized is None:
                    continue
                key = (sanitized["domain"], sanitized["path"], sanitized["name"])
                # Always restore session cookies (no expires); for persistent cookies only fill missing ones
                # so newer on-disk Chromium cookies are never overwritten by older snapshots.
                if "expires" not in sanitized or key not in existing_keys:
                    to_add.append(sanitized)

            if to_add:
                try:
                    context.add_cookies(to_add)
                    restored = len(to_add)
                except Exception:
                    for item in to_add:
                        try:
                            context.add_cookies([item])
                            restored += 1
                        except Exception:
                            continue

        if saved_storage:
            try:
                storage_json = json.dumps(saved_storage, ensure_ascii=False)
                init_js = (
                    "(() => {\n"
                    "  try {\n"
                    f"    const saved = {storage_json};\n"
                    "    const items = saved[window.location.origin];\n"
                    "    if (!items) return;\n"
                    "    for (const [k, v] of Object.entries(items)) {\n"
                    "      if (window.sessionStorage.getItem(k) === null) {\n"
                    "        window.sessionStorage.setItem(k, v);\n"
                    "      }\n"
                    "    }\n"
                    "  } catch (_e) {}\n"
                    "})();"
                )
                context.add_init_script(init_js)
            except Exception:
                pass

        return restored

    def save_context_session(
        self,
        context: BrowserContext,
        channel: str | None = None,
        *,
        pages: list[Page] | None = None,
    ) -> int:
        """
        Capture live cookies (including HttpOnly & Session Cookies) and per-origin sessionStorage
        from an active BrowserContext and merge them into the encrypted session vault.
        """
        if self._vault is None:
            return 0
        chan = self._active_channel if channel is None else channel
        try:
            live_cookies = context.cookies()
        except Exception:
            return 0
        if not live_cookies:
            return 0

        now_ts = time.time()
        existing_state = self._load_session_state(chan)
        merged_cookies: dict[tuple[str, str, str], dict[str, Any]] = {}

        # Retain valid saved cookies for other portals, then overlay live cookies from this session.
        for c in existing_state.get("cookies", []):
            if not isinstance(c, dict):
                continue
            clean = sanitize_cookie_for_add(c, now=now_ts)
            if clean is not None:
                merged_cookies[(clean["domain"], clean["path"], clean["name"])] = clean

        for c in live_cookies:
            if not isinstance(c, dict):
                continue
            clean = sanitize_cookie_for_add(c, now=now_ts)
            if clean is not None:
                merged_cookies[(clean["domain"], clean["path"], clean["name"])] = clean

        merged_storage: dict[str, dict[str, str]] = {}
        for origin, kv in existing_state.get("session_storage", {}).items():
            if isinstance(origin, str) and isinstance(kv, dict) and kv:
                merged_storage[origin] = {str(k): str(v) for k, v in kv.items() if isinstance(k, str)}

        active_pages = pages if pages is not None else []
        if not active_pages:
            try:
                active_pages = list(context.pages)
            except Exception:
                active_pages = []

        for p in active_pages:
            try:
                u = p.url or ""
                if not u.startswith(("http://", "https://")):
                    continue
                parsed = urlparse(u)
                origin = f"{parsed.scheme}://{parsed.netloc}"
                data = p.evaluate(
                    """() => {
                        const out = {};
                        for (let i = 0; i < window.sessionStorage.length; i++) {
                            const k = window.sessionStorage.key(i);
                            if (!k) continue;
                            const v = window.sessionStorage.getItem(k);
                            if (v !== null) out[k] = v;
                        }
                        return out;
                    }"""
                )
                if isinstance(data, dict) and data:
                    serialized = json.dumps(data, ensure_ascii=False)
                    if len(serialized.encode("utf-8")) <= _MAX_STORAGE_BYTES_PER_ORIGIN:
                        merged_storage[origin] = {str(k): str(v) for k, v in data.items()}
            except Exception:
                continue

        if len(merged_storage) > _MAX_STORAGE_ORIGINS:
            for old_origin in list(merged_storage.keys())[:-_MAX_STORAGE_ORIGINS]:
                merged_storage.pop(old_origin, None)

        final_cookies = list(merged_cookies.values())
        self._write_session_state(
            chan,
            {"cookies": final_cookies, "session_storage": merged_storage},
        )
        return len(final_cookies)

    # ───────────────────────── Browser Context Lifecycle ─────────────────────────

    @contextmanager
    def open_context(self, *, headless: bool = False, minimized: bool = False) -> Iterator[BrowserContext]:
        """Open a channel-isolated persistent browser context with restored session cookies."""
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        with _BROWSER_LOCK:
            pw = sync_playwright().start()
            context: BrowserContext | None = None
            chosen_channel: str | None = None
            last_error: Exception | None = None
            try:
                args = [
                    "--no-first-run",
                    "--no-default-browser-check",
                ]
                if not headless and minimized:
                    # Place window off-screen on launch and minimize via CDP so background checks never steal focus.
                    args.extend(["--window-position=-32000,-32000", "--window-size=1280,860"])
                elif not headless:
                    # Always restore interactive login windows onto the visible screen.
                    args.extend(["--window-position=120,70", "--window-size=1280,860"])

                candidates = _channel_candidates(self._preferred_channel)
                if (self._preferred_channel or "auto").lower().strip() == "auto":
                    # Stay pinned to whichever browser channel already holds an encrypted session vault
                    # so auto mode never drifts to an empty Edge/Chrome profile across restarts.
                    candidates = sorted(
                        candidates,
                        key=lambda ch: (
                            self._session_file(ch).exists(),
                            self._session_file(ch).stat().st_mtime if self._session_file(ch).exists() else 0.0,
                        ),
                        reverse=True,
                    )

                for channel in candidates:
                    chan_dir = self._profile_dir / f"profile_{channel or 'chromium'}"
                    chan_dir.mkdir(parents=True, exist_ok=True)
                    kwargs: dict[str, Any] = {
                        "user_data_dir": str(chan_dir),
                        "headless": headless,
                        "args": args,
                        "viewport": {"width": 1280, "height": 860},
                        "locale": "zh-CN",
                    }
                    if channel is not None:
                        kwargs["channel"] = channel
                    try:
                        context = pw.chromium.launch_persistent_context(**kwargs)
                        chosen_channel = channel
                        break
                    except Exception as exc:
                        last_error = exc
                        continue
                if context is None:
                    raise RuntimeError(
                        "无法启动浏览器运行环境。请确认本机已安装 Microsoft Edge 或 Google Chrome，"
                        f"或执行 playwright install chromium。（详细错误：{last_error}）"
                    )

                self._active_channel = chosen_channel
                if not headless and minimized:
                    _set_window_state(context, "minimized")
                elif not headless:
                    _set_window_state(context, "normal")

                self.restore_context_session(context, chosen_channel)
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

    def open_interactive_login(
        self,
        start_url: str,
        *,
        on_snapshot: Callable[[str, str], None] | None = None,
    ) -> InteractiveLoginResult:
        """
        Launch a visible browser window so the user can sign in and view their manuscript list.
        Passively captures visited pages, persists encrypted session cookies + sessionStorage live
        while open, and streams snapshots immediately without waiting for the window to close.
        """
        final_url = start_url
        snapshots_by_url: dict[str, str] = {}
        last_emitted_sig: dict[str, tuple[int, int]] = {}
        self._interactive_active = True
        self._live_scan_event.clear()

        try:
            with self.open_context(headless=False, minimized=False) as ctx:
                page: Page = ctx.pages[0] if ctx.pages else ctx.new_page()
                if start_url:
                    try:
                        page.goto(start_url, wait_until="domcontentloaded", timeout=45_000)
                    except Exception:
                        pass

                def _capture_page(p: Page, force_emit: bool = False) -> None:
                    nonlocal final_url
                    try:
                        u = p.url
                        if not u or not u.startswith(("http://", "https://")):
                            return
                        final_url = u
                        html = p.content()
                        if not html or len(html) <= 300:
                            return
                        snapshots_by_url[u] = html
                        if len(snapshots_by_url) > 14:
                            oldest = next(iter(snapshots_by_url))
                            snapshots_by_url.pop(oldest, None)
                        sig = (len(html), hash(html[:4000]) ^ hash(html[-4000:]))
                        if on_snapshot is not None and (force_emit or last_emitted_sig.get(u) != sig):
                            last_emitted_sig[u] = sig
                            on_snapshot(u, html)
                    except Exception:
                        pass

                ieee_switched_signin = False
                tick = 0
                while ctx.pages:
                    tick += 1
                    # IEEE Author Portal lands unauthenticated users on "Create an IEEE Account";
                    # click its "Sign In" link once so the user lands directly on the login form.
                    if not ieee_switched_signin:
                        for p in list(ctx.pages):
                            try:
                                if "showcreateaccount.html" in (p.url or "").lower():
                                    loc = p.locator("a:has-text('Sign In'):visible").first
                                    if loc.count() > 0:
                                        loc.click(timeout=2000)
                                        ieee_switched_signin = True
                                        break
                            except Exception:
                                pass

                    forced = self._live_scan_event.is_set()
                    if forced:
                        self._live_scan_event.clear()
                    if forced or tick % 3 == 0:
                        live_pages = list(ctx.pages)
                        for p in live_pages:
                            _capture_page(p, force_emit=forced)
                        # Continuously persist session cookies & sessionStorage while the user's browser is open,
                        # because closing the browser via the X button terminates CDP before `finally`.
                        self.save_context_session(ctx, pages=live_pages)
                    try:
                        ctx.pages[0].wait_for_timeout(450)
                    except Exception:
                        break
        finally:
            self._interactive_active = False
            self._live_scan_event.clear()

        return InteractiveLoginResult(
            final_url=final_url,
            snapshots=list(snapshots_by_url.items()),
        )
