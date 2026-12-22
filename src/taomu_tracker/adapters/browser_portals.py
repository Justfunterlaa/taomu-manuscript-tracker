"""
Zero-password browser-session adapters with verified live URLs, redirect stabilization,
human-verification detection, journal presets, and live interactive page capture.

No adapter ever collects, stores, or auto-fills portal credentials: users sign in
directly inside the real desktop browser window (supporting Email, ORCID, SSO, 2FA).
"""

from __future__ import annotations

from html import unescape
import re
import time
from typing import Callable
from urllib.parse import urljoin

from playwright.sync_api import Page

from ..core.browser import BrowserSessionManager, collect_frame_snapshots, wait_for_stable_page
from ..core.models import CheckResult, ParsedManuscript, PortalAccount, Stage
from ..core.normalize import (
    classify_stage,
    clean_text,
    is_boilerplate_text,
    normalize_date,
    normalize_due_date,
    normalize_status_text,
)
from .base import AdapterField, AdapterMeta, BasePortalAdapter, JournalPreset
from .table_extractor import (
    extract_manuscripts_from_html,
    looks_like_challenge_page,
    looks_like_login_page,
)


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
    """
    if not html or ("submission status" not in html.lower() and "manuscript id" not in html.lower()):
        return []

    overview_hrefs = [
        urljoin(base_url, unescape(m.group(1))) if base_url else unescape(m.group(1))
        for m in re.finditer(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>[^<]*(?:submission\s+overview|revise\s+submission)',
            html,
            flags=re.IGNORECASE,
        )
    ]

    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", "\n", html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(
        r"</?(div|section|article|li|tr|td|th|dt|dd|p|h[1-6]|br|span)[^>]*>",
        "\n",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = unescape(re.sub(r"<[^>]+>", " ", cleaned))
    lines = [clean_text(ln) for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if ln]

    results: list[ParsedManuscript] = []
    anchor_indices = [i for i, ln in enumerate(lines) if re.fullmatch(r"submission\s+status:?", ln, re.IGNORECASE)]

    for card_idx, pos in enumerate(anchor_indices):
        status = ""
        mid = ""
        submitted = ""
        due = ""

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
            if low in ("due date", "revision due", "revision deadline", "submit revision by", "deadline") and nxt and not due:
                due = normalize_due_date(nxt)
                i += 2
                continue
            if not due and re.match(r"^(?:due\s+(?:by|on)|revision\s+due|submit\s+revision\s+by|deadline)\b", low):
                parsed_due = normalize_due_date(lines[i])
                if parsed_due:
                    due = parsed_due
            i += 1

        # Skip dashboard filter dropdowns ("Submission Status: All Submission Statuses")
        # and require at least a Manuscript ID or submission date to confirm a real submission card.
        low_status = status.lower()
        if not status or low_status.startswith("all ") or low_status in ("select", "any", "status"):
            continue
        if not mid and not submitted:
            continue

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
                    "revise submission",
                    "request an extension",
                    "due by ",
                    "further information will be emailed",
                    "this submission is under",
                    "my submissions",
                    "submitted on",
                    "submission started",
                    "manuscript id",
                    "find a publication",
                    "author role",
                    "all publications",
                    "all submission",
                    "all roles",
                    "sort by",
                    "filter by",
                )
            ) or low in ("publication", "publications", "filter", "search", "status"):
                break
            if low in _PAPER_TYPES or len(cand) < 4:
                continue
            header_lines.append(cand)
        header_lines.reverse()

        journal = default_journal
        title = ""
        if len(header_lines) >= 2:
            journal = header_lines[-2]
            title = header_lines[-1]
        elif len(header_lines) == 1:
            title = header_lines[0]

        if not title and not mid:
            continue

        detail_url = overview_hrefs[len(results)] if len(results) < len(overview_hrefs) else base_url
        results.append(
            ParsedManuscript(
                journal=journal,
                manuscript_id=mid,
                title=title or mid,
                raw_status=status,
                submitted_date=submitted,
                due_date=due,
                detail_url=detail_url,
            )
        )

    return _dedupe_manuscripts(results)


def _extract_cards_from_html(html: str, default_journal: str, base_url: str = "") -> list[ParsedManuscript]:
    """Pure-Python fallback extractor for modern SPA pages."""
    if not html:
        return []
    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", "\n", html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"</?(div|section|article|li|tr|p|h[1-6]|br)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = unescape(re.sub(r"<[^>]+>", " ", cleaned))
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
            elif not sub_date and re.search(
                r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}\s+[A-Za-z]{3}\s+20\d{2}\b", w
            ):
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
    """DOM card extractor fallback for modern SPA portals."""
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
            if is_boilerplate_text(ln):
                continue
            cand_status = normalize_status_text(ln)
            if not status and len(cand_status) <= 80 and classify_stage(cand_status) != Stage.UNKNOWN:
                status = cand_status
            elif not mid and len(ln) <= 45 and id_re.search(ln):
                mid = id_re.search(ln).group(1)  # type: ignore[union-attr]
            elif not sub_date and re.search(
                r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}\s+[A-Za-z]{3}\s+20\d{2}\b", ln
            ):
                sub_date = normalize_date(ln)
            elif len(ln) > len(title) and len(ln) >= 16 and not is_boilerplate_text(ln):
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
    headless: bool = False,
    post_load_hook: Callable[[Page], None] | None = None,
    use_card_extractor: bool = False,
    allow_js_fallback: bool = False,
) -> CheckResult:
    """Pure read-only session check: never auto-fills forms; asks the user to sign in via webpage when expired."""
    if not target_url:
        return CheckResult(
            account_id=account.id,
            ok=False,
            message="请先填写该期刊的投稿网址，再点击「打开网页登录」。",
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
                message="该平台触发了安全校验，请点击「打开网页登录」在浏览器窗口中完成验证并查看稿件页。",
            )

        if looks_like_login_page(html, cur_url, title):
            return CheckResult(
                account_id=account.id,
                ok=False,
                needs_login=True,
                message="会话未登录或已过期，请点击「打开网页登录」在弹出的网页中完成登录。",
            )

        if post_load_hook is not None:
            try:
                post_load_hook(page)
                cur_url, title, html = wait_for_stable_page(page, max_wait_s=10.0)
            except Exception:
                pass

        def _extract_precision(cur_h: str, cur_u: str) -> list[ParsedManuscript]:
            """Run deterministic HTML parsers only; never race stale HTML against live JS DOM."""
            found_items: list[ParsedManuscript] = []
            if use_card_extractor:
                found_items.extend(extract_rex_manuscripts(cur_h, account.display_name, base_url=cur_u))
            if not found_items:
                for doc_url, doc_html in collect_frame_snapshots(page):
                    found_items.extend(
                        extract_manuscripts_from_html(
                            doc_html,
                            base_url=doc_url,
                            default_journal=account.display_name,
                        )
                    )
            return _dedupe_manuscripts(found_items)

        deduped = _extract_precision(html, cur_url)

        # Modern React/SPA portals (IEEE ReX, Springer SNAPP, Wiley ReX) often render the page shell
        # before the async submissions XHR finishes; wait up to 12s using precision HTML parsing first.
        if not deduped and use_card_extractor:
            spa_deadline = time.monotonic() + 12.0
            empty_hints = (
                "no submissions",
                "0 submissions",
                "haven't started any",
                "you have no manuscripts",
                "暂无稿件",
            )
            while time.monotonic() < spa_deadline:
                try:
                    page.wait_for_timeout(900)
                    cur_url = page.url or cur_url
                    title = (page.title() or title).strip()
                    html = page.content() or html
                except Exception:
                    break
                if looks_like_challenge_page(html, cur_url, title):
                    return CheckResult(
                        account_id=account.id,
                        ok=False,
                        needs_login=True,
                        message="该平台触发了安全校验，请点击「打开网页登录」在浏览器窗口中完成验证并查看稿件页。",
                    )
                if looks_like_login_page(html, cur_url, title):
                    return CheckResult(
                        account_id=account.id,
                        ok=False,
                        needs_login=True,
                        message="会话未登录或已过期，请点击「打开网页登录」在弹出的网页中完成登录。",
                    )
                deduped = _extract_precision(html, cur_url)
                if deduped:
                    break
                low_html = html.lower()
                if any(hint in low_html for hint in empty_hints):
                    break

        # Only after the full precision wait finishes empty, try generic JS card fallback on non-ReX portals.
        if not deduped and use_card_extractor and allow_js_fallback:
            try:
                cur_url = page.url or cur_url
                html = page.content() or html
            except Exception:
                pass
            deduped = _extract_precision(html, cur_url)
            if not deduped:
                deduped = _card_js_extractor(page, account.display_name)

        # Persist renewed session cookies & OIDC tokens so sliding sessions stay alive across restarts.
        browser.save_context_session(ctx, pages=[page])

        return CheckResult(
            account_id=account.id,
            ok=True,
            manuscripts=deduped,
            message=(
                f"同步完成，共识别 {len(deduped)} 篇稿件"
                if deduped
                else "已登录但当前页未检测到稿件列表（可点「打开网页登录」切到作者稿件页）"
            ),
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
    """Adds live and post-session HTML extraction from pages the user opened during webpage login."""

    use_card_fallback: bool = False
    allow_heuristic_fallback: bool = True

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
            if not found and self.use_card_fallback and self.allow_heuristic_fallback:
                found = _extract_cards_from_html(html, account.display_name, base_url=url)
            if found:
                collected.extend(found)
        return _dedupe_manuscripts(collected)


class IEEEAuthorPortalAdapter(_BaseBrowserAdapter):
    """Tracks submissions on IEEE Author Portal (Research Exchange) via direct webpage login."""

    use_card_fallback = True
    allow_heuristic_fallback = False
    meta = AdapterMeta(
        id="ieee_portal",
        name="IEEE Author Portal",
        publisher="IEEE",
        section="major",
        badge_text="IE",
        badge_color="#00629B",
        summary="新版 IEEE 统一投稿看板，点「网页登录」直接弹出官网登录，自动同步旗下期刊稿件",
        default_url="https://ieee.submission.researchexchange.com/submission/dashboard",
        supports_interactive_login=True,
        quick_connect=True,
        help_text="无需在软件里填账号密码。直接弹出 IEEE 官方网页，登录后进入 My Submissions 即可实时同步稿件。",
        fields=(
            AdapterField(
                key="portal_url",
                label="IEEE Author Portal 网址",
                placeholder="https://ieee.submission.researchexchange.com/submission/dashboard",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
            allow_js_fallback=False,
        )


class ScholarOneAdapter(_BaseBrowserAdapter):
    """Tracks IEEE and other publishers hosted on ScholarOne Manuscripts via direct webpage login."""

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
        help_text="从下方选择常用 IEEE 期刊或粘贴你的 ScholarOne 网址，然后直接弹出官方网页由你登录进入 Author Center。",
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
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url,
            headless=headless,
            post_load_hook=_scholarone_navigate_author,
        )


class SpringerNatureAdapter(_BaseBrowserAdapter):
    """Tracks submissions on Springer Nature Submissions (SNAPP) via direct webpage login."""

    use_card_fallback = True
    meta = AdapterMeta(
        id="springer_nature",
        name="Springer Nature",
        publisher="Springer Nature",
        section="major",
        badge_text="SN",
        badge_color="#0F5288",
        summary="Nature 系列、Scientific Reports、BMC 全系期刊，点「网页登录」直达官网登录",
        default_url="https://submission.springernature.com/your-submissions",
        supports_interactive_login=True,
        quick_connect=True,
        help_text="无需填密码，直接弹出 Springer Nature 网页完成账号或 ORCID 登录，进入 Your Submissions 即自动同步。",
        fields=(
            AdapterField(
                key="portal_url",
                label="稿件列表网址",
                placeholder="https://submission.springernature.com/your-submissions",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
            allow_js_fallback=True,
        )


class WileyAdapter(_BaseBrowserAdapter):
    """Tracks submissions on Wiley Research Exchange and Author Services via direct webpage login."""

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
        help_text="选择 Wiley Research Exchange 或 Author Services 入口后，直接弹出网页完成 Wiley CONNECT 登录即可。",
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

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
            allow_js_fallback=True,
        )


class MDPIAdapter(_BaseBrowserAdapter):
    """Tracks submissions on MDPI SuSy Author Dashboard via direct webpage login."""

    use_card_fallback = True
    meta = AdapterMeta(
        id="mdpi",
        name="MDPI SuSy",
        publisher="MDPI",
        section="major",
        badge_text="MD",
        badge_color="#2E5A88",
        summary="Sensors、Applied Sciences、Remote Sensing 等 MDPI 全系期刊，直接网页登录",
        default_url="https://susy.mdpi.com/user/manuscripts/status",
        supports_interactive_login=True,
        quick_connect=True,
        help_text="无需填密码，直接弹出 MDPI SuSy 网页完成登录并查看 Manuscripts Status 页即可自动同步。",
        fields=(
            AdapterField(
                key="portal_url",
                label="MDPI 状态页网址",
                placeholder="https://susy.mdpi.com/user/manuscripts/status",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            use_card_extractor=True,
            allow_js_fallback=True,
        )


class PaperPlazaAdapter(_BaseBrowserAdapter):
    """Tracks IEEE CSS/RAS PaperCept and IFAC PaperPlaza submissions via direct webpage login."""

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
        help_text="选择 IEEE CSS、IEEE RAS 或 IFAC 站点入口后，直接弹出网页输入你的 PIN 与密码登录即可。",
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
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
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
        help_text="填写具体期刊的 Editorial Manager 网址（格式通常为 https://www.editorialmanager.com/期刊代码/default2.aspx），保存后将直接弹出网页由你登录。",
        fields=(
            AdapterField(
                key="portal_url",
                label="具体期刊 Editorial Manager 网址",
                placeholder="https://www.editorialmanager.com/期刊代码/default2.aspx",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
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
        summary="OJS、eJournalPress、玛格泰克、中文期刊采编系统等任意投稿网页",
        default_url="",
        supports_interactive_login=True,
        help_text="粘贴任意投稿网站网址，保存后直接弹出浏览器网页由你登录并进入稿件列表页，软件将自动识别页面中的稿件与状态。",
        fields=(
            AdapterField(
                key="portal_url",
                label="投稿网站 / 稿件列表网址",
                placeholder="https://your-journal.example.org/author/submissions",
                required=True,
            ),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = False) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url,
            headless=headless,
            use_card_extractor=True,
        )
