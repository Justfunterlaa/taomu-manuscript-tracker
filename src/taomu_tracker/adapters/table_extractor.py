"""
Clean-room HTML table and card heuristic extractor for academic manuscript portals.

Uses Python standard library html.parser so extraction is fast, deterministic,
testable offline without a browser, and free of third-party scraping dependencies.
"""

from __future__ import annotations

from html.parser import HTMLParser
import re
from urllib.parse import urljoin, urlparse

from ..core.models import ParsedManuscript, Stage
from ..core.normalize import classify_stage, clean_text, normalize_date, normalize_due_date

_HEADER_PATTERNS: dict[str, tuple[str, ...]] = {
    "manuscript_id": (
        r"\b(manuscript|submission|paper|article|tracking|ref)\s*(id|no|number|#)\b",
        r"\bid\b",
        r"稿件号",
        r"编号",
    ),
    "title": (
        r"\b(manuscript\s+)?title\b",
        r"\bpaper\s+title\b",
        r"\barticle\s+title\b",
        r"标题",
        r"题目",
    ),
    "status": (
        r"\b(current\s+)?status\b",
        r"\bdecision\b",
        r"\bstage\b",
        r"\bstate\b",
        r"状态",
        r"进度",
        r"决定",
    ),
    "journal": (
        r"\bjournal\b",
        r"\bconference\b",
        r"\bvenue\b",
        r"\bpublication\b",
        r"期刊",
        r"会议",
    ),
    "submitted_date": (
        r"\b(date\s+)?submitted\b",
        r"\bsubmission\s+date\b",
        r"\bcreated\b",
        r"\bdate\s+created\b",
        r"投稿日期",
        r"提交日期",
        r"收稿日期",
    ),
    "updated_date": (
        r"\bstatus\s+date\b",
        r"\blast\s+updated?\b",
        r"\bupdated?\b",
        r"\bdecision\s+date\b",
        r"更新日期",
        r"状态日期",
    ),
    "due_date": (
        r"\b(revision\s+)?due(\s+(date|by|on))?\b",
        r"\bdeadline\b",
        r"submit(\s+revision)?\s+by",
        r"截稿",
        r"截止",
        r"返修.*(日期|时间)",
    ),
}

_COMPILED_HEADERS: dict[str, list[re.Pattern[str]]] = {
    k: [re.compile(p, re.IGNORECASE) for p in pats] for k, pats in _HEADER_PATTERNS.items()
}

_LOGIN_HINTS = re.compile(
    r"(sign\s+in|log\s*in|forgot\s+password|user\s*id|orcid\s+sign\s+in|create\s+account|登录|忘记密码)",
    re.IGNORECASE,
)

_SSO_HOST_HINTS = (
    "ieee.org/profile",
    "scienceconnect.io",
    "idp.springernature.com",
    "idp-personal-authenticator.springernature.com",
    "auth.mdpi.com",
    "orcid.org/signin",
    "orcid.org/oauth",
    "login.elsevier.com",
    "id.elsevier.com",
)

_CHALLENGE_TITLE_RE = re.compile(
    r"(just\s+a\s+moment|请稍候|attention\s+required|access\s+denied|request\s+rejected|verify\s+you\s+are\s+human|checking\s+your\s+browser|security\s+check)",
    re.IGNORECASE,
)

_CHALLENGE_HTML_RE = re.compile(
    r"(__cf_chl_|cf-browser-verification|turnstile|g-recaptcha|hcaptcha|px-captcha|aws-waf)",
    re.IGNORECASE,
)

_ID_CANDIDATE = re.compile(
    r"\b([A-Z]{2,10}[-_/]\d{2,4}[-_/][A-Z0-9.-]{2,20}|[A-Z]{2,8}-\d{4,10}|\d{4}\.\d{4,5}(?:v\d+)?)\b"
)


class _TableParser(HTMLParser):
    """Collects all HTML tables as lists of rows of (cell_text, first_href, is_header)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[tuple[str, str, bool]]]] = []
        self.page_title: str = ""
        self._in_title = False
        self._in_ignored = 0
        self._table_stack: list[list[list[tuple[str, str, bool]]]] = []
        self._current_row: list[tuple[str, str, bool]] | None = None
        self._in_cell = False
        self._cell_is_header = False
        self._cell_parts: list[str] = []
        self._cell_href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "template"):
            self._in_ignored += 1
            return
        if self._in_ignored:
            return
        if t == "title":
            self._in_title = True
        elif t == "table":
            self._table_stack.append([])
        elif t == "tr" and self._table_stack:
            self._current_row = []
        elif t in ("td", "th") and self._current_row is not None:
            self._in_cell = True
            self._cell_is_header = t == "th"
            self._cell_parts = []
            self._cell_href = ""
        elif t == "a" and self._in_cell and not self._cell_href:
            for k, v in attrs:
                if k.lower() == "href" and v and not v.lower().startswith("javascript:"):
                    self._cell_href = v.strip()
                    break
        elif t == "br" and self._in_cell:
            self._cell_parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "template"):
            self._in_ignored = max(0, self._in_ignored - 1)
            return
        if self._in_ignored:
            return
        if t == "title":
            self._in_title = False
        elif t in ("td", "th") and self._in_cell and self._current_row is not None:
            text = clean_text(" ".join(self._cell_parts))
            self._current_row.append((text, self._cell_href, self._cell_is_header))
            self._in_cell = False
        elif t == "tr" and self._current_row is not None and self._table_stack:
            if any(cell[0] for cell in self._current_row):
                self._table_stack[-1].append(self._current_row)
            self._current_row = None
        elif t == "table" and self._table_stack:
            finished = self._table_stack.pop()
            if finished:
                self.tables.append(finished)

    def handle_data(self, data: str) -> None:
        if self._in_ignored:
            return
        if self._in_title:
            self.page_title += data
        if self._in_cell:
            self._cell_parts.append(data)


def looks_like_challenge_page(html: str, url: str = "", title: str = "") -> bool:
    """Detect Cloudflare, Akamai Access Denied, or human verification gates."""
    if title and _CHALLENGE_TITLE_RE.search(title):
        return True
    if "__cf_chl_" in (url or ""):
        return True
    if html and len(html) < 40_000:
        if _CHALLENGE_HTML_RE.search(html):
            return True
        if re.search(r"<title[^>]*>[^<]*(just a moment|请稍候|access denied|attention required)", html, re.IGNORECASE):
            return True
    return False


def looks_like_login_page(html: str, url: str = "", title: str = "") -> bool:
    """Heuristically detect whether the current page is an SSO/login gate rather than a dashboard."""
    lower_url = (url or "").lower()
    if any(hint in lower_url for hint in _SSO_HOST_HINTS):
        return True
    if not html:
        return False
    has_password_input = bool(re.search(r'<input[^>]+type=["\']?password["\']?', html, re.IGNORECASE))
    if has_password_input:
        return True
    if title and re.search(r"(log\s*in|sign\s*in|connect|登录)", title, re.IGNORECASE):
        if _LOGIN_HINTS.search(html):
            return True
    if any(tok in lower_url for tok in ("/login", "/signin", "sign-in", "autosignin", "oauth", "sso")):
        if _LOGIN_HINTS.search(html):
            return True
    return False


def _match_header_role(text: str) -> str | None:
    cleaned = clean_text(text)
    if not cleaned or len(cleaned) > 64:
        return None
    for role, patterns in _COMPILED_HEADERS.items():
        for pat in patterns:
            if pat.search(cleaned):
                return role
    return None


def _derive_journal_name(page_title: str, base_url: str, fallback: str) -> str:
    if fallback:
        return clean_text(fallback)
    title = clean_text(page_title)
    if title:
        cleaned = re.sub(
            r"\s*[-|:]\s*(ScholarOne Manuscripts|Editorial Manager|Author Center|Author Dashboard|Submissions).*$",
            "",
            title,
            flags=re.IGNORECASE,
        ).strip()
        if cleaned and len(cleaned) <= 90:
            return cleaned
    host = urlparse(base_url).hostname or ""
    return host or "Academic Portal"


def extract_manuscripts_from_html(
    html: str,
    *,
    base_url: str = "",
    default_journal: str = "",
) -> list[ParsedManuscript]:
    """
    Scan HTML tables and extract manuscript rows by header semantics or column content heuristics.
    """
    parser = _TableParser()
    parser.feed(html or "")
    journal_fallback = _derive_journal_name(parser.page_title, base_url, default_journal)
    results: list[ParsedManuscript] = []
    seen_keys: set[tuple[str, str]] = set()

    for table in parser.tables:
        if len(table) < 2:
            continue

        header_idx = -1
        col_map: dict[str, int] = {}
        for idx in range(min(2, len(table))):
            row = table[idx]
            candidate_map: dict[str, int] = {}
            for col_i, (cell_text, _, _) in enumerate(row):
                role = _match_header_role(cell_text)
                if role and role not in candidate_map:
                    candidate_map[role] = col_i
            if "status" in candidate_map and ("title" in candidate_map or "manuscript_id" in candidate_map):
                header_idx = idx
                col_map = candidate_map
                break

        if header_idx >= 0:
            for row in table[header_idx + 1 :]:
                if all(c[2] for c in row):
                    continue
                status_text = _cell(row, col_map.get("status"))
                title_text = _cell(row, col_map.get("title"))
                mid_text = _cell(row, col_map.get("manuscript_id"))
                if not status_text or (not title_text and not mid_text):
                    continue
                if re.search(
                    r"no\s+(manuscripts?|submissions?|records?)\s+found|暂无|没有记录",
                    title_text + " " + status_text,
                    re.IGNORECASE,
                ):
                    continue
                journal_text = _cell(row, col_map.get("journal")) or journal_fallback
                sub_date = normalize_date(_cell(row, col_map.get("submitted_date")))
                upd_date = normalize_date(_cell(row, col_map.get("updated_date")))
                due_date = normalize_due_date(_cell(row, col_map.get("due_date")))
                if not due_date:
                    for cell_txt, _, _ in row:
                        if re.search(r"\b(?:due\s+(?:by|on)|deadline)\b|截稿|截止", cell_txt, re.IGNORECASE):
                            due_date = normalize_due_date(cell_txt)
                            if due_date:
                                break
                href = _href(row, col_map.get("title")) or _href(row, col_map.get("manuscript_id"))
                detail_url = urljoin(base_url, href) if href and base_url else href

                dedup_key = (mid_text.lower(), title_text.lower())
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                results.append(
                    ParsedManuscript(
                        journal=journal_text,
                        manuscript_id=mid_text,
                        title=title_text or mid_text,
                        raw_status=status_text,
                        submitted_date=sub_date,
                        updated_date=upd_date,
                        due_date=due_date,
                        detail_url=detail_url,
                    )
                )
            continue

        # Fallback: headerless manuscript table
        for row in table:
            if len(row) < 3:
                continue
            texts = [c[0] for c in row]
            status_idx = -1
            for i, txt in enumerate(texts):
                if txt and len(txt) <= 120 and classify_stage(txt) != Stage.UNKNOWN:
                    status_idx = i
                    break
            if status_idx < 0:
                continue
            mid = ""
            title = ""
            for i, txt in enumerate(texts):
                if i == status_idx or not txt:
                    continue
                if not mid and _ID_CANDIDATE.search(txt) and len(txt) <= 45:
                    mid = _ID_CANDIDATE.search(txt).group(1)  # type: ignore[union-attr]
                elif len(txt) > len(title) and len(txt) >= 12:
                    title = txt
            if not title and not mid:
                continue
            dedup_key = (mid.lower(), title.lower())
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            results.append(
                ParsedManuscript(
                    journal=journal_fallback,
                    manuscript_id=mid,
                    title=title or mid,
                    raw_status=texts[status_idx],
                )
            )

    return results


def _cell(row: list[tuple[str, str, bool]], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return row[idx][0]


def _href(row: list[tuple[str, str, bool]], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return row[idx][1]
