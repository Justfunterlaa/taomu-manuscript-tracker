"""
Browser-session adapters with verified live URLs, redirect stabilization,
human-verification detection, journal quick-presets, and passive interactive capture.
"""

from __future__ import annotations

import re
from typing import Callable

from playwright.sync_api import Page

from ..core.browser import BrowserSessionManager, collect_frame_snapshots, wait_for_stable_page
from ..core.models import CheckResult, ParsedManuscript, PortalAccount, Stage
from ..core.normalize import classify_stage, clean_text, normalize_date
from html import unescape
from urllib.parse import urljoin
from .base import AdapterField, AdapterMeta, BasePortalAdapter, JournalPreset
from .table_extractor import (
    extract_manuscripts_from_html,
    looks_like_challenge_page,
    looks_like_login_page,
)


def _attempt_form_fill(page: Page, username: str, password: str) -> bool:
    """Best-effort generic login form filler when the user explicitly saved credentials."""
    if not username or not password:
        return False
    try:
        pwd_loc = page.locator("input[type='password']:visible").first
        if pwd_loc.count() == 0:
            return False
        user_loc = page.locator(
            "input[type='email']:visible, input[name*='user' i]:visible, "
            "input[name*='login' i]:visible, input[id*='user' i]:visible, "
            "input[type='text']:visible"
        ).first
        if user_loc.count() == 0:
            return False
        user_loc.fill(username, timeout=4000)
        pwd_loc.fill(password, timeout=4000)
        submit = page.locator(
            "button[type='submit']:visible, input[type='submit']:visible, "
            "button:has-text('Sign in'):visible, button:has-text('Log in'):visible, "
            "button:has-text('Login'):visible"
        ).first
        if submit.count() > 0:
            submit.click(timeout=5000)
        else:
            pwd_loc.press("Enter")
        return True
    except Exception:
        return False


def _dedupe_manuscripts(items: list[ParsedManuscript]) -> list[ParsedManuscript]:
    deduped: list[ParsedManuscript] = []
    seen: set[tuple[str, str]] = set()
    for m in items:
        key = (clean_text(m.manuscript_id).lower(), clean_text(m.title).lower())
        if key not in seen:
            seen.add(key)
            deduped.append(m)
    return deduped


_PAPER_TYPES = {
    "regular paper",
    "short paper",
    "full paper",
    "brief paper",
    "letter",
    "letters",
    "correspondence",
    "research article",
    "original article",
    "review article",
    "survey paper",
    "technical note",
    "communication",
    "perspective",
    "comment",
    "editorial",
}


def extract_rex_manuscripts(html: str, default_journal: str, base_url: str = "") -> list[ParsedManuscript]:
    """
    Precision parser for Atypon Research Exchange dashboards (IEEE Author Portal, Wiley ReX).

    Each card presents:
      <Journal Name>
      <Article Type> (e.g., Regular Paper)
      <Manuscript Title>
      Submission Status   <Status>
      Manuscript ID       <ID>
      Submitted On        <Date by Author>
      Submission Started  <Date by Author>
      [Submission overview ->]
    """
    if not html or ("submission status" not in html.lower() and "manuscript id" not in html.lower()):
        return []

    # Preserve submission overview hrefs in order if present
    overview_hrefs = [
        urljoin(base_url, unescape(m.group(1))) if base_url else unescape(m.group(1))
        for m in re.finditer(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>[^<]*submission\s+overview',
            html,
            flags=re.IGNORECASE,
        )
    ]

    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", "\n", html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"</?(div|section|article|li|tr|td|th|dt|dd|p|h[1-6]|br|span)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = unescape(re.sub(r"<[^>]+>", " ", cleaned))
    lines = [clean_text(ln) for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if ln]

    results: list[ParsedManuscript] = []
    anchor_indices = [i for i, ln in enumerate(lines) if re.fullmatch(r"submission\s+status:?", ln, re.IGNORECASE)]

    for card_idx, pos in enumerate(anchor_indices):
        status = ""
        mid = ""
        submitted = ""

        # Parse label/value pairs right after "Submission Status"
        end_scan = anchor_indices[card_idx + 1] if card_idx + 1 < len(anchor_indices) else min(len(lines), pos + 18)
        i = pos
        while i < end_scan:
            low = lines[i].lower().rstrip(":")
            nxt = lines[i + 1] if i + 1 < end_scan else ""
            if low == "submission status" and nxt:
                status = nxt
                i += 2
                continue
            if low in ("manuscript id", "submission id") and nxt:
                mid = nxt
                i += 2
                continue
            if low in ("submitted on", "submission started") and nxt and not submitted:
                submitted = normalize_date(nxt)
                i += 2
                continue
            i += 1

        if not status:
            continue

        # Look backwards up to 8 lines (stopping at previous card's "Submission overview") for Journal & Title
        back_limit = max(0, pos - 8)
        if card_idx > 0:
            back_limit = max(back_limit, anchor_indices[card_idx - 1] + 2)
        header_lines: list[str] = []
        for j in range(pos - 1, back_limit - 1, -1):
            cand = lines[j]
            low = cand.lower()
            if any(
                stop in low
                for stop in (
                    "submission overview",
                    "further information will be emailed",
                    "this submission is under",
                    "my submissions",
                    "submitted on",
                    "submission started",
                    "manuscript id",
                    "find a publication",
                )
            ):
                break
            if low in _PAPER_TYPES:
                continue
            if len(cand) < 4:
                continue
            header_lines.append(cand)
        header_lines.reverse()

        journal = default_journal
        title = ""
        if len(header_lines) >= 2:
            journal = header_lines[0]
            title = header_lines[-1]
        elif len(header_lines) == 1:
            title = header_lines[0]

        if not title and not mid:
            continue

        detail_url = overview_hrefs[card_idx] if card_idx < len(overview_hrefs) else base_url
        results.append(
            ParsedManuscript(
                journal=journal,
                manuscript_id=mid,
                title=title or mid,
                raw_status=status,
                submitted_date=submitted,
                detail_url=detail_url,
            )
        )

    return _dedupe_manuscripts(results)


def _extract_cards_from_html(html: str, default_journal: str, base_url: str = "") -> list[ParsedManuscript]:
    """
    Lightweight pure-Python fallback extractor for modern SPA pages (IEEE ReX, Springer Nature,
    Wiley, MDPI) when captured passively from HTML snapshots without a live DOM.
    """
    if not html:
        return []
    # Strip scripts/styles and split blocks cleanly
    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", "\n", html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"</?(div|section|article|li|tr|p|h[1-6]|br)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    lines = [clean_text(ln) for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if ln]

    id_re = re.compile(r"\b([A-Z]{2,10}[-_/]\d{2,4}[-_/][A-Z0-9.-]{2,20}|[a-z]{2,10}-\d{5,9})\b", re.IGNORECASE)
    results: list[ParsedManuscript] = []
    for idx, ln in enumerate(lines):
        if len(ln) > 80 or classify_stage(ln) == Stage.UNKNOWN:
            continue
        window = lines[max(0, idx - 4) : min(len(lines), idx + 4)]
        mid = ""
        title = ""
        sub_date = ""
        for w in window:
            if w == ln:
                continue
            if not mid and len(w) <= 45 and id_re.search(w):
                mid = id_re.search(w).group(1)  # type: ignore[union-attr]
            elif not sub_date and re.search(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}\s+[A-Za-z]{3}\s+20\d{2}\b", w):
                sub_date = normalize_date(w)
            elif len(w) > len(title) and 18 <= len(w) <= 240 and classify_stage(w) == Stage.UNKNOWN:
                title = w
        if title and (mid or len(title) >= 24):
            results.append(
                ParsedManuscript(
                    journal=default_journal,
                    manuscript_id=mid,
                    title=title,
                    raw_status=ln,
                    submitted_date=sub_date,
                    detail_url=base_url,
                )
            )
    return _dedupe_manuscripts(results)


def _card_js_extractor(page: Page, default_journal: str) -> list[ParsedManuscript]:
    """DOM card extractor for modern SPA portals (IEEE Author Portal, Springer Nature, MDPI, Wiley)."""
    script = """
    () => {
      const cards = Array.from(document.querySelectorAll(
        'article, [class*="submission" i], [class*="manuscript" i], [data-testid*="submission" i], tr'
      ));
      const out = [];
      const seen = new Set();
      for (const el of cards) {
        const text = (el.innerText || '').trim();
        if (!text || text.length < 25 || text.length > 1200) continue;
        const lines = text.split(/\\n+/).map(s => s.trim()).filter(Boolean);
        if (lines.length < 2) continue;
        const key = lines.slice(0, 3).join('|');
        if (seen.has(key)) continue;
        const link = el.querySelector('a[href]');
        seen.add(key);
        out.push({ lines: lines.slice(0, 10), href: link ? link.href : '' });
        if (out.length >= 40) break;
      }
      return out;
    }
    """
    try:
        raw_cards = page.evaluate(script)
    except Exception:
        return []
    items: list[ParsedManuscript] = []
    id_re = re.compile(r"\b([A-Z]{2,10}[-_/]\d{2,4}[-_/][A-Z0-9.-]{2,20}|[a-z0-9]{2,8}-\d{5,9})\b", re.IGNORECASE)
    for card in raw_cards or []:
        lines: list[str] = card.get("lines") or []
        status = ""
        mid = ""
        title = ""
        sub_date = ""
        for ln in lines:
            if not status and len(ln) <= 90 and classify_stage(ln) != Stage.UNKNOWN:
                status = ln
            elif not mid and len(ln) <= 45 and id_re.search(ln):
                mid = id_re.search(ln).group(1)  # type: ignore[union-attr]
            elif not sub_date and re.search(
                r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}\s+[A-Za-z]{3}\s+20\d{2}\b", ln
            ):
                sub_date = normalize_date(ln)
            elif len(ln) > len(title) and len(ln) >= 16:
                title = ln
        if status and (title or mid):
            items.append(
                ParsedManuscript(
                    journal=default_journal,
                    manuscript_id=mid,
                    title=title or mid,
                    raw_status=status,
                    submitted_date=sub_date,
                    detail_url=card.get("href") or "",
                )
            )
    return _dedupe_manuscripts(items)


def _poll_browser_portal(
    account: PortalAccount,
    browser: BrowserSessionManager,
    *,
    target_url: str,
    headless: bool = True,
    post_load_hook: Callable[[Page], None] | None = None,
    use_card_extractor: bool = False,
) -> CheckResult:
    """Shared read-only browser workflow resilient to SSO redirect chains and verification gates."""
    if not target_url:
        return CheckResult(
            account_id=account.id,
            ok=False,
            message="请先填写具体的期刊投稿网址，或点击「浏览器登录」进入作者稿件页。",
        )

    with browser.open_context(headless=headless, minimized=(not headless)) as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=35_000)
        except Exception as exc:
            err_msg = str(exc).splitlines()[0]
            if "interrupted by another navigation" not in err_msg.lower():
                return CheckResult(
                    account_id=account.id,
                    ok=False,
                    message=f"无法访问该网址（请确认网络或代理可用）：{err_msg[:120]}",
                )

        cur_url, title, html = wait_for_stable_page(page, max_wait_s=22.0)

        if looks_like_challenge_page(html, cur_url, title):
            return CheckResult(
                account_id=account.id,
                ok=False,
                needs_login=True,
                message="该平台启用了安全校验或防机器人验证，请点击「浏览器登录」在可见窗口完成验证并打开稿件页。",
            )

        if looks_like_login_page(html, cur_url, title):
            if account.username and account.password:
                if _attempt_form_fill(page, account.username, account.password):
                    cur_url, title, html = wait_for_stable_page(page, max_wait_s=15.0)
            if looks_like_challenge_page(html, cur_url, title):
                return CheckResult(
                    account_id=account.id,
                    ok=False,
                    needs_login=True,
                    message="登录过程触发了站点人机验证，请点击「浏览器登录」在可见窗口手动完成。",
                )
            if looks_like_login_page(html, cur_url, title):
                return CheckResult(
                    account_id=account.id,
                    ok=False,
                    needs_login=True,
                    message="当前尚未登录该平台，请点击「浏览器登录」在弹出的 Edge 窗口完成一次登录。",
                )

        if post_load_hook is not None:
            try:
                post_load_hook(page)
                cur_url, title, html = wait_for_stable_page(page, max_wait_s=10.0)
            except Exception:
                pass

        manuscripts: list[ParsedManuscript] = []
        # 1. Precision Research Exchange parser (IEEE Author Portal / Wiley ReX)
        if use_card_extractor:
            manuscripts.extend(extract_rex_manuscripts(html, account.display_name, base_url=cur_url))

        # 2. Classic HTML tables across all frames (ScholarOne / Editorial Manager / PaperPlaza / OJS)
        if not manuscripts:
            for doc_url, doc_html in collect_frame_snapshots(page):
                found = extract_manuscripts_from_html(
                    doc_html,
                    base_url=doc_url,
                    default_journal=account.display_name,
                )
                manuscripts.extend(found)

        # 3. Generic SPA card DOM fallback
        if not manuscripts and use_card_extractor:
            manuscripts.extend(_card_js_extractor(page, account.display_name))

        deduped = _dedupe_manuscripts(manuscripts)
        return CheckResult(
            account_id=account.id,
            ok=True,
            manuscripts=deduped,
            message=f"同步完成，共识别 {len(deduped)} 篇稿件" if deduped else "已登录但当前页未检测到稿件表格（可点「浏览器登录」切到作者稿件列表页）",
        )


def _scholarone_navigate_author(page: Page) -> None:
    for label in ("Author", "Submitted Manuscripts", "Manuscripts with Decisions"):
        loc = page.locator(f"a:has-text('{label}'):visible").first
        if loc.count() > 0:
            try:
                loc.click(timeout=5000)
                break
            except Exception:
                continue


class _BaseBrowserAdapter(BasePortalAdapter):
    """Adds passive HTML snapshot extraction after the user closes the interactive login browser."""

    use_card_fallback: bool = False

    def parse_captured_snapshots(
        self,
        account: PortalAccount,
        snapshots: list[tuple[str, str]],
    ) -> list[ParsedManuscript]:
        collected: list[ParsedManuscript] = []
        for url, html in reversed(snapshots):
            if looks_like_login_page(html, url) or looks_like_challenge_page(html, url):
                continue
            found: list[ParsedManuscript] = []
            if self.use_card_fallback:
                found = extract_rex_manuscripts(html, account.display_name, base_url=url)
            if not found:
                found = extract_manuscripts_from_html(html, base_url=url, default_journal=account.display_name)
            if not found and self.use_card_fallback:
                found = _extract_cards_from_html(html, account.display_name, base_url=url)
            if found:
                collected.extend(found)
        return _dedupe_manuscripts(collected)


class IEEEAuthorPortalAdapter(_BaseBrowserAdapter):
    """Tracks submissions on IEEE Author Portal (Research Exchange)."""

    use_card_fallback = True
    meta = AdapterMeta(
        id="ieee_portal",
        name="IEEE Author Portal",
        publisher="IEEE",
        section="major",
        badge_text="IE",
        badge_color="#00629B",
        summary="新版 IEEE 统一投稿看板，一次登录自动同步旗下新系统期刊稿件",
        default_url="https://ieee.submission.researchexchange.com/submission/dashboard",
        supports_interactive_login=True,
        help_text="点击「打开浏览器登录」，登录 IEEE 账号进入 My Submissions 看板后，软件会自动实时导入稿件，看到同步成功提示即可关闭浏览器。",
        fields=(
            AdapterField(
                key="portal_url",
                label="IEEE Author Portal 网址",
                placeholder="https://ieee.submission.researchexchange.com/submission/dashboard",
                required=True,
            ),
            AdapterField(key="username", label="IEEE 邮箱（选填，推荐直接浏览器登录）"),
            AdapterField(key="password", label="密码（选填，本机 DPAPI 加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
        )


class ScholarOneAdapter(_BaseBrowserAdapter):
    """Tracks IEEE and other publishers hosted on ScholarOne Manuscripts."""

    meta = AdapterMeta(
        id="scholarone",
        name="ScholarOne 期刊",
        publisher="IEEE / ScholarOne",
        section="major",
        badge_text="S1",
        badge_color="#1E4E79",
        summary="IEEE TPAMI、TNNLS、TII、TMI、T-RO、T-ASE 以及 Wiley / Taylor & Francis 等",
        default_url="",
        supports_interactive_login=True,
        help_text="ScholarOne 每个期刊有独立子网址。可在下方快捷选择常见 IEEE 期刊，或直接粘贴你的期刊投稿网址，再点「打开浏览器登录」进入 Author Center。",
        presets=(
            JournalPreset("自定义 ScholarOne 网址（手动填写）", ""),
            JournalPreset("IEEE TPAMI (mc.manuscriptcentral.com/tpami-cs)", "https://mc.manuscriptcentral.com/tpami-cs", "IEEE TPAMI"),
            JournalPreset("IEEE TNNLS (mc.manuscriptcentral.com/tnnls)", "https://mc.manuscriptcentral.com/tnnls", "IEEE TNNLS"),
            JournalPreset("IEEE TII (mc.manuscriptcentral.com/tii)", "https://mc.manuscriptcentral.com/tii", "IEEE TII"),
            JournalPreset("IEEE TMI (mc.manuscriptcentral.com/tmi-ieee)", "https://mc.manuscriptcentral.com/tmi-ieee", "IEEE TMI"),
            JournalPreset("IEEE T-RO (mc.manuscriptcentral.com/t-ro)", "https://mc.manuscriptcentral.com/t-ro", "IEEE T-RO"),
            JournalPreset("IEEE T-ASE (mc.manuscriptcentral.com/t-ase)", "https://mc.manuscriptcentral.com/t-ase", "IEEE T-ASE"),
            JournalPreset("IEEE TIP (mc.manuscriptcentral.com/tip-ieee)", "https://mc.manuscriptcentral.com/tip-ieee", "IEEE TIP"),
            JournalPreset("IEEE/CAA JAS (mc03.manuscriptcentral.com/ieee-jas)", "https://mc03.manuscriptcentral.com/ieee-jas", "IEEE/CAA JAS"),
        ),
        fields=(
            AdapterField(
                key="portal_url",
                label="期刊 ScholarOne 网址",
                placeholder="例如 https://mc.manuscriptcentral.com/tpami-cs",
                required=True,
            ),
            AdapterField(key="username", label="账号 / 邮箱（选填）"),
            AdapterField(key="password", label="密码（选填，本机加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url,
            headless=headless,
            post_load_hook=_scholarone_navigate_author,
        )


class SpringerNatureAdapter(_BaseBrowserAdapter):
    """Tracks submissions on Springer Nature Submissions (SNAPP)."""

    use_card_fallback = True
    meta = AdapterMeta(
        id="springer_nature",
        name="Springer Nature",
        publisher="Springer Nature",
        section="major",
        badge_text="SN",
        badge_color="#0F5288",
        summary="Nature 系列、Scientific Reports、BMC 全系期刊 SNAPP 投稿平台",
        default_url="https://submission.springernature.com/your-submissions",
        supports_interactive_login=True,
        help_text="点击「打开浏览器登录」完成 Springer Nature 或 ORCID 登录，进入 Your Submissions 稿件列表后关闭浏览器即可同步。",
        fields=(
            AdapterField(
                key="portal_url",
                label="稿件列表网址",
                placeholder="https://submission.springernature.com/your-submissions",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
        )


class WileyAdapter(_BaseBrowserAdapter):
    """Tracks submissions on Wiley Research Exchange and Author Services."""

    use_card_fallback = True
    meta = AdapterMeta(
        id="wiley",
        name="Wiley 投稿看板",
        publisher="Wiley",
        section="major",
        badge_text="WL",
        badge_color="#1D5F4F",
        summary="Advanced Science、Advanced Functional Materials 等 Wiley 期刊",
        default_url="https://submission.wiley.com/",
        supports_interactive_login=True,
        help_text="Wiley 新系统已迁至 submission.wiley.com（也支持 authors.wiley.com 作者中心），点击「打开浏览器登录」完成 Wiley CONNECT 登录即可。",
        presets=(
            JournalPreset("Wiley Research Exchange 投稿看板 (submission.wiley.com)", "https://submission.wiley.com/", "Wiley Research Exchange"),
            JournalPreset("Wiley Author Services 作者中心 (authors.wiley.com)", "https://authors.wiley.com/", "Wiley Author Services"),
        ),
        fields=(
            AdapterField(
                key="portal_url",
                label="Wiley 看板网址",
                placeholder="https://submission.wiley.com/",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
        )


class MDPIAdapter(_BaseBrowserAdapter):
    """Tracks submissions on MDPI SuSy Author Dashboard."""

    use_card_fallback = True
    meta = AdapterMeta(
        id="mdpi",
        name="MDPI SuSy",
        publisher="MDPI",
        section="major",
        badge_text="MD",
        badge_color="#2E5A88",
        summary="Sensors、Applied Sciences、Remote Sensing 等 MDPI 全系期刊",
        default_url="https://susy.mdpi.com/user/manuscripts/status",
        supports_interactive_login=True,
        help_text="MDPI 开启了防爬虫保护，请直接点击「打开浏览器登录」在可见窗口完成登录并打开 Manuscripts Status 页，关闭窗口即自动同步。",
        fields=(
            AdapterField(
                key="portal_url",
                label="MDPI 状态页网址",
                placeholder="https://susy.mdpi.com/user/manuscripts/status",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
        )


class PaperPlazaAdapter(_BaseBrowserAdapter):
    """Tracks IEEE CSS/RAS PaperCept and IFAC PaperPlaza submissions."""

    meta = AdapterMeta(
        id="paperplaza",
        name="PaperCept / IFAC",
        publisher="IEEE CSS / RAS / IFAC",
        section="major",
        badge_text="PP",
        badge_color="#4B5563",
        summary="IEEE TAC、TCST、L-CSS、CDC、ICRA、IROS 与 Automatica / IFAC",
        default_url="https://css.paperplaza.net/conferences/scripts/start.pl",
        supports_interactive_login=True,
        help_text="直接从下方选择 IEEE CSS、IEEE RAS 或 IFAC 真实入口网址，点击「打开浏览器登录」输入 PIN 与密码即可。",
        presets=(
            JournalPreset("IEEE CSS PaperPlaza (TAC / TCST / L-CSS / CDC / ACC)", "https://css.paperplaza.net/conferences/scripts/start.pl", "IEEE CSS PaperPlaza"),
            JournalPreset("IEEE RAS PaperCept (RA-L / ICRA / IROS / CASE)", "https://ras.papercept.net/conferences/scripts/start.pl", "IEEE RAS PaperCept"),
            JournalPreset("IFAC PaperPlaza (Automatica / IFAC 大会)", "https://ifac-sms.org/conferences/scripts/start.pl", "IFAC PaperPlaza"),
        ),
        fields=(
            AdapterField(
                key="portal_url",
                label="站点入口网址",
                placeholder="https://css.paperplaza.net/conferences/scripts/start.pl",
                required=True,
            ),
            AdapterField(key="username", label="PIN（选填）"),
            AdapterField(key="password", label="密码（选填，本机加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
        )


class EditorialManagerAdapter(_BaseBrowserAdapter):
    """Tracks Springer, Elsevier, PLOS, and Cell Press journals on Editorial Manager."""

    meta = AdapterMeta(
        id="editorial_manager",
        name="Editorial Manager",
        publisher="Editorial Manager",
        section="major",
        badge_text="EM",
        badge_color="#6B4C7A",
        summary="Springer、Elsevier、PLOS、Cell Press 等使用 EM 系统的具体期刊",
        default_url="",
        supports_interactive_login=True,
        help_text="注意：Editorial Manager 没有统一总入口，必须填写具体期刊的 EM 网址（格式通常为 https://www.editorialmanager.com/期刊代码/default2.aspx），可在期刊官网点击 Submit Paper 获取。",
        fields=(
            AdapterField(
                key="portal_url",
                label="具体期刊 Editorial Manager 网址",
                placeholder="https://www.editorialmanager.com/期刊代码/default2.aspx",
                required=True,
            ),
            AdapterField(key="username", label="用户名（选填）"),
            AdapterField(key="password", label="密码（选填，本机加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url,
            headless=headless,
        )


class GenericWebPortalAdapter(_BaseBrowserAdapter):
    """Universal table/card scanner for OJS, eJournalPress, Chinese journal portals, and custom websites."""

    use_card_fallback = True
    meta = AdapterMeta(
        id="generic_web",
        name="通用投稿网站",
        publisher="自定义期刊 / 中文采编",
        section="other",
        badge_text="WEB",
        badge_color="#245C4F",
        summary="OJS、eJournalPress、玛格泰克、中国知网/高校中文期刊采编等任意投稿页",
        default_url="",
        supports_interactive_login=True,
        help_text="粘贴任意投稿网站的登录页或作者稿件列表页网址，点击「打开浏览器登录」进入能看到稿件表格的页面后关闭窗口，系统将自动提取稿件与状态。",
        fields=(
            AdapterField(
                key="portal_url",
                label="投稿网站 / 稿件列表网址",
                placeholder="https://your-journal.example.org/author/submissions",
                required=True,
            ),
            AdapterField(key="username", label="账号（选填）"),
            AdapterField(key="password", label="密码（选填，本机加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url,
            headless=headless,
            use_card_extractor=True,
        )
