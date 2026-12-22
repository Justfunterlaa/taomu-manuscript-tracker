"""Clean-room manuscript status normalization, date parsing, and stable ID helpers."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime

from .models import Stage

# Ordered from most terminal/specific to general workflow stages.
_STAGE_PATTERNS: list[tuple[Stage, tuple[str, ...]]] = [
    (
        Stage.WITHDRAWN,
        (
            r"\bwithdrawn\b",
            r"\bunsubmitted\b",
            r"\bincomplete\b",
            r"\bdraft\b",
            r"\bremoved\b",
            r"撤稿",
            r"草稿",
            r"未提交",
        ),
    ),
    (
        Stage.REVISION,
        (
            r"reject\s*(and|&|/)\s*resubmit",
            r"\brevis(e|ion)\b",
            r"\bmajor\s+revision\b",
            r"\bminor\s+revision\b",
            r"\bresubmit\b",
            r"awaiting\s+author",
            r"returned\s+to\s+author",
            r"author\s+revision",
            r"modify\s+and\s+resubmit",
            r"needs?\s+revision",
            r"修改",
            r"返修",
            r"退修",
            r"大修",
            r"小修",
        ),
    ),
    (
        Stage.ACCEPTED,
        (
            r"\baccept(ed|ance)?\b",
            r"\bin\s+production\b",
            r"\bproofs?\b",
            r"\bpublished\b",
            r"\bcamera[\s-]*ready\b",
            r"final\s+files",
            r"transfer\s+copyright",
            r"已接收",
            r"接收",
            r"录用",
            r"已发表",
        ),
    ),
    (
        Stage.REJECTED,
        (
            r"\breject(ed|ion)?\b",
            r"\bdeclin(e|ed)\b",
            r"\bdesk\s+reject",
            r"\bnot\s+accept",
            r"\bclosed\s+without\s+review",
            r"拒稿",
            r"退稿",
            r"不予录用",
        ),
    ),
    (
        Stage.DECISION,
        (
            r"decision\s+in\s+process",
            r"awaiting\s+(final\s+)?decision",
            r"decision\s+pending",
            r"pending\s+decision",
            r"awaiting\s+(eic|ed|editor[\s-]+in[\s-]+chief)",
            r"awaiting\s+recommendation",
            r"recommendation\s+made",
            r"required\s+reviews\s+completed",
            r"ready\s+for\s+decision",
            r"待决定",
            r"等待决定",
            r"终审",
        ),
    ),
    (
        Stage.UNDER_REVIEW,
        (
            r"under\s+review",
            r"in\s+(peer\s+)?review",
            r"peer\s+review",
            r"reviewers?\s+(invited|assigned|selected|agreed|completed)",
            r"awaiting\s+reviewer",
            r"awaiting\s+referee",
            r"in\s+evaluation",
            r"reviews?\s+received",
            r"外审",
            r"审稿中",
            r"评审中",
        ),
    ),
    (
        Stage.EDITORIAL,
        (
            r"with\s+(the\s+)?editor",
            r"editor\s+(assigned|invited|handling)",
            r"awaiting\s+(admin|ae|se|associate\s+editor|handling\s+editor|editorial)",
            r"(technical|quality|initial|editorial)\s+(check|screening|assessment|review)",
            r"adm\s+processing",
            r"editorial\s+assessment",
            r"manuscript\s+received",
            r"编辑处理",
            r"初审",
            r"形式审查",
            r"编辑评估",
        ),
    ),
    (
        Stage.SUBMITTED,
        (
            r"\bsubmitted\b",
            r"new\s+submission",
            r"submission\s+received",
            r"manuscript\s+submitted",
            r"submitted\s+to\s+journal",
            r"已投稿",
            r"新投稿",
            r"已提交",
        ),
    ),
]

_COMPILED_PATTERNS: list[tuple[Stage, list[re.Pattern[str]]]] = [
    (stage, [re.compile(pat, re.IGNORECASE) for pat in pats])
    for stage, pats in _STAGE_PATTERNS
]

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %B %Y",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%Y-%m-%dT%H:%M:%S",
)


def classify_stage(raw_status: str) -> Stage:
    """Classify a raw journal status string into a normalized workflow stage."""
    cleaned = clean_text(raw_status)
    if not cleaned:
        return Stage.UNKNOWN
    for stage, patterns in _COMPILED_PATTERNS:
        for pat in patterns:
            if pat.search(cleaned):
                return stage
    return Stage.UNKNOWN


_STATUS_LABEL_PREFIX_RE = re.compile(
    r"^(?:submission\s+status|manuscript\s+status|current\s+status|paper\s+status|status|当前状态|稿件状态|状态)\s*[:：\-]?\s+",
    re.IGNORECASE,
)

_BOILERPLATE_SUBSTRINGS = (
    "this submission is under consideration",
    "cannot be edited",
    "further information will be emailed",
    "learn about what to do if your manuscript",
    "learn about what happens once your article",
    "submission overview",
    "find a publication",
    "all publications",
    "all submission statuses",
)


def clean_text(value: str | None) -> str:
    """Collapse repeated whitespace and strip control characters."""
    if not value:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def normalize_status_text(raw: str | None) -> str:
    """Clean raw status strings and strip accidental field-label prefixes like 'Submission Status '."""
    text = clean_text(raw)
    if not text:
        return ""
    stripped = _STATUS_LABEL_PREFIX_RE.sub("", text).strip()
    return stripped or text


def is_boilerplate_text(value: str | None) -> bool:
    """Return True if text is known portal helper copy rather than a real manuscript title or status."""
    low = clean_text(value).lower()
    if not low:
        return False
    return any(tok in low for tok in _BOILERPLATE_SUBSTRINGS)


def normalize_date(raw: str | None) -> str:
    """Convert common academic portal date strings into YYYY-MM-DD when possible."""
    text = clean_text(raw)
    if not text:
        return ""

    # ISO timestamp prefix
    iso_match = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if iso_match:
        return iso_match.group(1)

    # Strip trailing author attribution ("15 December 2026 by Tao Shi") and time chunks
    trimmed = re.sub(r"\s+by\s+.*$", "", text, flags=re.IGNORECASE).strip()
    trimmed = re.sub(r"\s+\d{1,2}:\d{2}(:\d{2})?.*$", "", trimmed).strip()
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(trimmed, fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue

    # Chinese date format: 2026年12月21日
    zh_match = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?", text)
    if zh_match:
        y, m, d = (int(zh_match.group(1)), int(zh_match.group(2)), int(zh_match.group(3)))
        return f"{y:04d}-{m:02d}-{d:02d}"

    return text[:32]


def normalize_due_date(raw: str | None) -> str:
    """
    Parse revision deadline strings into 'YYYY-MM-DD HH:MM' (when time is given) or 'YYYY-MM-DD'.
    Examples:
      'Due by 5 January 2027 at 12:59 GMT+8' -> '2027-01-05 12:59'
      'Revision Due: 15-Jan-2027' -> '2027-01-15'
    """
    text = clean_text(raw)
    if not text:
        return ""

    stripped = re.sub(
        r"^(?:revision\s+)?(?:due(?:\s+(?:date|by|on))?|submit(?:\s+revision)?\s+by|deadline|回复截稿时间|返修截稿时间|截稿时间|截止日期)\s*[:：]?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    if not stripped:
        return ""

    time_part = ""
    tm = re.search(r"\b(?:at\s+)?(\d{1,2}:\d{2})(?::\d{2})?\b", stripped, flags=re.IGNORECASE)
    if tm:
        hh, mm = tm.group(1).split(":")
        time_part = f"{int(hh):02d}:{int(mm):02d}"
        date_only = stripped[: tm.start()].strip(" ,|-")
    else:
        date_only = re.sub(r"\s*(?:GMT|UTC)[+-]?\d*(?::\d{2})?.*$", "", stripped, flags=re.IGNORECASE).strip()

    norm_d = normalize_date(date_only or stripped)
    if not norm_d:
        return ""
    if time_part and re.match(r"^\d{4}-\d{2}-\d{2}$", norm_d):
        return f"{norm_d} {time_part}"
    return norm_d


def format_due_countdown(due_date: str, now_dt: datetime | None = None) -> tuple[str, int | None]:
    """Return a concise due-date label with remaining day countdown and signed days-left count."""
    cleaned = clean_text(due_date)
    if not cleaned:
        return "", None
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", cleaned)
    if not m:
        return cleaned, None
    try:
        due_d = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        ref = (now_dt or datetime.now()).date()
        days = (due_d - ref).days
    except ValueError:
        return cleaned, None

    if days > 0:
        return f"{cleaned}（剩 {days} 天）", days
    if days == 0:
        return f"{cleaned}（今日截止）", 0
    return f"{cleaned}（已超期 {-days} 天）", days


def build_manuscript_uid(account_id: str, manuscript_id: str, title: str) -> str:
    """Create a stable, deterministic key for a manuscript within a portal account."""
    mid = clean_text(manuscript_id).lower()
    if mid:
        # Strip revision suffixes like .R1 / -R2 only if the core ID stays unique? Keep exact ID
        # so distinct submissions never collide, while normalizing whitespace/case.
        basis = f"{account_id}::id::{mid}"
    else:
        norm_title = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", clean_text(title).lower())
        basis = f"{account_id}::title::{norm_title}"
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]
    return f"ms_{digest}"
