"""
Browser-session adapters for major academic submission portals:
IEEE ScholarOne, IEEE Author Portal, Springer Nature, Editorial Manager,
MDPI, Wiley, PaperPlaza/PaperCept, and Generic Web Table portals.

All adapters operate strictly read-only against the user's local persistent Chromium profile.
"""

from __future__ import annotations

from typing import Callable

from playwright.sync_api import Page

from ..core.browser import BrowserSessionManager
from ..core.models import CheckResult, ParsedManuscript, PortalAccount
from ..core.normalize import clean_text
from .base import AdapterField, AdapterMeta, BasePortalAdapter
from .table_extractor import extract_manuscripts_from_html, looks_like_login_page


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
        page.wait_for_load_state("networkidle", timeout=15_000)
        return True
    except Exception:
        return False


def _collect_all_frame_html(page: Page) -> list[tuple[str, str]]:
    """Collect (url, html) from main document and accessible child frames."""
    docs: list[tuple[str, str]] = []
    for frame in page.frames:
        try:
            html = frame.content()
            if html:
                docs.append((frame.url or page.url, html))
        except Exception:
            continue
    return docs


def _poll_browser_portal(
    account: PortalAccount,
    browser: BrowserSessionManager,
    *,
    target_url: str,
    headless: bool = True,
    post_load_hook: Callable[[Page], None] | None = None,
    extra_parser: Callable[[Page, str], list[ParsedManuscript]] | None = None,
) -> CheckResult:
    """Shared read-only browser workflow: open URL -> auto-login if configured -> extract manuscripts."""
    if not target_url:
        return CheckResult(
            account_id=account.id,
            ok=False,
            message="请先填写该投稿系统的网址，或通过「浏览器登录」进入作者稿件页。",
        )

    with browser.open_context(headless=headless) as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(target_url, wait_until="domcontentloaded", timeout=45_000)
        try:
            page.wait_for_load_state("networkidle", timeout=10_000)
        except Exception:
            page.wait_for_timeout(2000)

        html = page.content()
        if looks_like_login_page(html, page.url):
            if account.username and account.password:
                _attempt_form_fill(page, account.username, account.password)
                page.wait_for_timeout(2500)
                html = page.content()
            if looks_like_login_page(html, page.url):
                return CheckResult(
                    account_id=account.id,
                    ok=False,
                    needs_login=True,
                    message="需要登录或完成人机验证，请点击「浏览器登录」在可见窗口完成登录一次。",
                )

        if post_load_hook is not None:
            try:
                post_load_hook(page)
            except Exception:
                pass

        manuscripts: list[ParsedManuscript] = []
        if extra_parser is not None:
            try:
                manuscripts.extend(extra_parser(page, account.display_name))
            except Exception:
                pass

        if not manuscripts:
            for doc_url, doc_html in _collect_all_frame_html(page):
                found = extract_manuscripts_from_html(
                    doc_html,
                    base_url=doc_url,
                    default_journal=account.display_name,
                )
                manuscripts.extend(found)

        # Deduplicate by (manuscript_id, title)
        deduped: list[ParsedManuscript] = []
        seen: set[tuple[str, str]] = set()
        for m in manuscripts:
            k = (clean_text(m.manuscript_id).lower(), clean_text(m.title).lower())
            if k not in seen:
                seen.add(k)
                deduped.append(m)

        return CheckResult(
            account_id=account.id,
            ok=True,
            manuscripts=deduped,
            message=f"已扫描页面，共识别 {len(deduped)} 篇稿件",
        )


def _scholarone_navigate_author(page: Page) -> None:
    """If currently on ScholarOne welcome dashboard, enter the Author / Submitted Manuscripts view."""
    for label in ("Author", "Submitted Manuscripts", "Manuscripts with Decisions"):
        loc = page.locator(f"a:has-text('{label}'):visible").first
        if loc.count() > 0:
            try:
                loc.click(timeout=5000)
                page.wait_for_load_state("networkidle", timeout=10_000)
                break
            except Exception:
                continue


def _card_js_extractor(page: Page, default_journal: str) -> list[ParsedManuscript]:
    """
    Fallback DOM card extractor for modern SPA portals (IEEE Author Portal, Springer Nature,
    MDPI, Wiley) that render submissions as flex/grid cards instead of classic <table> elements.
    """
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
    from ..core.models import Stage
    from ..core.normalize import classify_stage, normalize_date
    import re

    raw_cards = page.evaluate(script)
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
            elif not sub_date and re.search(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b\d{1,2}\s+[A-Za-z]{3}\s+20\d{2}\b", ln):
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
    return items


class ScholarOneAdapter(BasePortalAdapter):
    """Tracks IEEE and other publishers hosted on ScholarOne Manuscripts (mc.manuscriptcentral.com)."""

    meta = AdapterMeta(
        id="scholarone",
        name="ScholarOne（IEEE / Wiley / Taylor & Francis 等）",
        category="主流期刊系统",
        summary="支持 IEEE TPAMI、TNNLS、TII、TMI 等以及各类 ScholarOne 期刊作者中心。",
        default_url="https://mc.manuscriptcentral.com/",
        supports_interactive_login=True,
        help_text="填写具体期刊的 ScholarOne 网址（如 https://mc.manuscriptcentral.com/tpami-cs），可保存账号自动登录或点「浏览器登录」保留会话。",
        fields=(
            AdapterField(
                key="portal_url",
                label="期刊 ScholarOne 网址",
                placeholder="https://mc.manuscriptcentral.com/你的期刊简写",
                required=True,
            ),
            AdapterField(key="username", label="账号 / 邮箱（选填，也可浏览器登录）", placeholder="name@university.edu"),
            AdapterField(key="password", label="密码（本地加密保存，选填）", secret=True),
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


class IEEEAuthorPortalAdapter(BasePortalAdapter):
    """Tracks submissions on IEEE Author Portal (Research Exchange)."""

    meta = AdapterMeta(
        id="ieee_portal",
        name="IEEE Author Portal",
        category="主流期刊系统",
        summary="支持新版 IEEE Author Portal 统一投稿看板，一次登录查看全部 IEEE 新系统稿件。",
        default_url="https://ieee.submission.researchexchange.com/",
        supports_interactive_login=True,
        help_text="点击「浏览器登录」登录 IEEE 账号进入 Submission Dashboard，关闭窗口后程序将自动复用本地会话后台查询。",
        fields=(
            AdapterField(
                key="portal_url",
                label="IEEE Author Portal 地址",
                placeholder="https://ieee.submission.researchexchange.com/",
                required=True,
            ),
            AdapterField(key="username", label="IEEE 邮箱账号（选填）", placeholder="name@university.edu"),
            AdapterField(key="password", label="密码（选填，本地加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            extra_parser=_card_js_extractor,
        )


class EditorialManagerAdapter(BasePortalAdapter):
    """Tracks Springer, Elsevier, PLOS, and Cell Press journals on Editorial Manager."""

    meta = AdapterMeta(
        id="editorial_manager",
        name="Editorial Manager（Springer / Elsevier / Cell 等）",
        category="主流期刊系统",
        summary="适用于全球众多采用 Editorial Manager 的期刊，登录后自动提取稿件列表状态。",
        default_url="https://www.editorialmanager.com/",
        supports_interactive_login=True,
        help_text="填写具体期刊的 Editorial Manager 地址（例如 https://www.editorialmanager.com/xxxx/），点击「浏览器登录」进入 Author Main Menu 即可。",
        fields=(
            AdapterField(
                key="portal_url",
                label="期刊 Editorial Manager 网址",
                placeholder="https://www.editorialmanager.com/期刊代码/",
                required=True,
            ),
            AdapterField(key="username", label="用户名（选填）"),
            AdapterField(key="password", label="密码（选填，本地加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url,
            headless=headless,
        )


class SpringerNatureAdapter(BasePortalAdapter):
    """Tracks submissions on Springer Nature Submissions (SNAPP)."""

    meta = AdapterMeta(
        id="springer_nature",
        name="Springer Nature（SNAPP）",
        category="主流期刊系统",
        summary="支持 Nature 系列、Scientific Reports、BMC 等 Springer Nature 新投稿平台。",
        default_url="https://submission.springernature.com/",
        supports_interactive_login=True,
        help_text="点击「浏览器登录」完成 Springer Nature 或 ORCID 登录并进入 Your Submissions 页面。",
        fields=(
            AdapterField(
                key="portal_url",
                label="稿件列表网址",
                placeholder="https://submission.springernature.com/",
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
            extra_parser=_card_js_extractor,
        )


class MDPIAdapter(BasePortalAdapter):
    """Tracks submissions on MDPI SuSy Author Dashboard."""

    meta = AdapterMeta(
        id="mdpi",
        name="MDPI SuSy",
        category="主流期刊系统",
        summary="支持 Sensors、Applied Sciences、Remote Sensing 等 MDPI 全系期刊。",
        default_url="https://susy.mdpi.com/user/manuscripts/status",
        supports_interactive_login=True,
        help_text="点击「浏览器登录」在 SuSy 完成登录，之后后台自动刷新状态。",
        fields=(
            AdapterField(
                key="portal_url",
                label="MDPI 稿件状态页网址",
                placeholder="https://susy.mdpi.com/user/manuscripts/status",
                required=True,
            ),
            AdapterField(key="username", label="MDPI 邮箱（选填）"),
            AdapterField(key="password", label="密码（选填，本地加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
            extra_parser=_card_js_extractor,
        )


class WileyAdapter(BasePortalAdapter):
    """Tracks submissions on Wiley Research Exchange."""

    meta = AdapterMeta(
        id="wiley",
        name="Wiley Research Exchange",
        category="主流期刊系统",
        summary="支持 Advanced Science、Advanced Functional Materials 等 Wiley 新门户期刊。",
        default_url="https://wiley.atyponrex.com/",
        supports_interactive_login=True,
        help_text="点击「浏览器登录」登录 Wiley 账号后进入作者投稿列表页面。",
        fields=(
            AdapterField(
                key="portal_url",
                label="Wiley 投稿看板网址",
                placeholder="https://wiley.atyponrex.com/",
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
            extra_parser=_card_js_extractor,
        )


class PaperPlazaAdapter(BasePortalAdapter):
    """Tracks IEEE CSS/RAS PaperCept and IFAC PaperPlaza submissions."""

    meta = AdapterMeta(
        id="paperplaza",
        name="PaperCept / IFAC PaperPlaza",
        category="控制与机器人期刊会议",
        summary="支持 IEEE TAC、TCST、L-CSS、CDC、ACC、ICRA、IROS 及 Automatica / IFAC。",
        default_url="https://css.paperplaza.net/conferences/scripts/start.pl",
        supports_interactive_login=True,
        help_text="填写对应站点地址（如 css.paperplaza.net、ras.papercept.net 或 ifac.papercept.net），使用 PIN 和密码或浏览器登录。",
        fields=(
            AdapterField(
                key="portal_url",
                label="PaperCept / PaperPlaza 网址",
                placeholder="https://css.paperplaza.net/conferences/scripts/start.pl",
                required=True,
            ),
            AdapterField(key="username", label="PIN（选填）"),
            AdapterField(key="password", label="密码（选填，本地加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url or self.meta.default_url,
            headless=headless,
        )


class GenericWebPortalAdapter(BasePortalAdapter):
    """Universal table/card scanner for OJS, eJournalPress, Chinese journal portals, and custom websites."""

    meta = AdapterMeta(
        id="generic_web",
        name="通用投稿网站（OJS / 中文期刊 / 自定义网址）",
        category="通用扩展",
        summary="适用于任意以表格或卡片展示稿件状态的投稿网站，包括 OJS、玛格泰克、采编系统及高校期刊平台。",
        default_url="",
        supports_interactive_login=True,
        help_text="填写任意投稿网站登录后的「稿件列表页」网址，先点「浏览器登录」完成一次登录，程序将自动识别表格中的稿件号、标题、状态与日期。",
        fields=(
            AdapterField(
                key="portal_url",
                label="稿件列表页网址",
                placeholder="https://your-journal.example.org/author/submissions",
                required=True,
            ),
            AdapterField(key="username", label="账号（选填）"),
            AdapterField(key="password", label="密码（选填，本地加密）", secret=True),
        ),
    )

    def check(self, account: PortalAccount, browser: BrowserSessionManager, *, headless: bool = True) -> CheckResult:
        return _poll_browser_portal(
            account,
            browser,
            target_url=account.portal_url,
            headless=headless,
            extra_parser=_card_js_extractor,
        )
