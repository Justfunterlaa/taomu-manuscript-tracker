"""Public API adapters that require zero browser automation: Elsevier Track, OpenReview, arXiv."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from ..core.browser import BrowserSessionManager
from ..core.models import CheckResult, ParsedManuscript, PortalAccount
from ..core.normalize import clean_text, normalize_date
from .base import AdapterField, AdapterMeta, BasePortalAdapter

_USER_AGENT = "TaomuManuscriptTracker/1.1 (+https://github.com/Justfunterlaa/taomu-manuscript-tracker)"
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
    hdrs = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_get_text(url: str, headers: dict[str, str] | None = None, timeout: int = 20) -> str:
    hdrs = {"User-Agent": _USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


# ───────────────────────── Elsevier Track Your Submission ─────────────────────────

def extract_elsevier_uuids(raw_text: str) -> list[str]:
    """Extract unique Elsevier tracking UUIDs from links or raw UUID lines."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _UUID_RE.findall(raw_text or ""):
        low = match.lower()
        if low not in seen:
            seen.add(low)
            found.append(low)
    return found


def parse_elsevier_payload(uuid_str: str, payload: dict[str, Any]) -> ParsedManuscript:
    """Parse an Elsevier track.authorhub.elsevier.com JSON response into a ParsedManuscript."""
    journal = clean_text(
        payload.get("JournalName")
        or payload.get("journalName")
        or payload.get("JournalAcronym")
        or "Elsevier"
    )
    title = clean_text(
        payload.get("ManuscriptTitle")
        or payload.get("DocumentTitle")
        or payload.get("title")
        or f"Elsevier Submission {uuid_str[:8]}"
    )
    mid = clean_text(
        payload.get("PubdNumber")
        or payload.get("DocumentId")
        or payload.get("ManuscriptNumber")
        or uuid_str[:8].upper()
    )

    events = payload.get("ReviewEvents") or payload.get("Events") or []
    inv = sum(1 for e in events if str(e.get("Event", "")).upper() == "REVIEWER_INVITED")
    acc = sum(1 for e in events if str(e.get("Event", "")).upper() == "REVIEWER_ACCEPTED")
    comp = sum(1 for e in events if str(e.get("Event", "")).upper() == "REVIEWER_COMPLETED")

    status_code = payload.get("Status")
    status_text = clean_text(
        payload.get("StatusDescription")
        or payload.get("LatestStatus")
        or payload.get("status")
        or ""
    )
    if not status_text:
        if isinstance(status_code, int):
            status_map = {
                1: "Submitted to Journal",
                2: "With Editor",
                3: "Under Review",
                4: "Required Reviews Completed",
                5: "Decision in Process",
                6: "Revision Requested",
                7: "Completed",
            }
            status_text = status_map.get(status_code, f"Status {status_code}")
        else:
            status_text = "Under Review" if (inv or acc or comp) else "Submitted to Journal"

    extra: dict[str, Any] = {"uuid": uuid_str}
    if inv or acc or comp:
        extra["review_summary"] = f"邀请 {inv} / 接受 {acc} / 完成 {comp}"
        status_text = f"{status_text} ({extra['review_summary']})"

    submitted = normalize_date(str(payload.get("SubmissionDate") or payload.get("FirstSubmittedDate") or ""))
    updated = normalize_date(str(payload.get("LastUpdated") or payload.get("LatestEventDate") or ""))
    return ParsedManuscript(
        journal=journal,
        manuscript_id=mid,
        title=title,
        raw_status=status_text,
        submitted_date=submitted,
        updated_date=updated,
        detail_url=f"https://track.authorhub.elsevier.com/?uuid={uuid_str}",
        extra=extra,
    )


class ElsevierTrackAdapter(BasePortalAdapter):
    """Tracks Elsevier submissions via email Track Your Submission UUID links without login."""

    meta = AdapterMeta(
        id="elsevier_track",
        name="Elsevier 追踪链接",
        publisher="Elsevier",
        section="major",
        badge_text="EL",
        badge_color="#E86E1C",
        summary="Pattern Recognition、Applied Energy、MedIA 等，粘贴邮件链接免登录直查审稿人数",
        default_url="https://track.authorhub.elsevier.com/",
        supports_interactive_login=False,
        help_text="直接粘贴 Elsevier 确认邮件里的 track.authorhub.elsevier.com/?uuid=... 链接，一行一个，无需账号密码。",
        fields=(
            AdapterField(
                key="tracking_links",
                label="追踪链接或 UUID（每行一个）",
                placeholder="https://track.authorhub.elsevier.com/?uuid=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                multiline=True,
                required=True,
            ),
        ),
    )

    def check(
        self,
        account: PortalAccount,
        browser: BrowserSessionManager,
        *,
        headless: bool = True,
    ) -> CheckResult:
        raw_links = str(account.config.get("tracking_links", "")) + "\n" + account.portal_url
        uuids = extract_elsevier_uuids(raw_links)
        if not uuids:
            return CheckResult(
                account_id=account.id,
                ok=False,
                message="未识别到有效的 Elsevier UUID，请检查追踪链接格式。",
            )

        manuscripts: list[ParsedManuscript] = []
        errors: list[str] = []
        for u in uuids:
            api_url = f"https://tnlkuelk67.execute-api.us-east-1.amazonaws.com/tracker/{u}"
            try:
                payload = _http_get_json(api_url)
                manuscripts.append(parse_elsevier_payload(u, payload))
            except Exception as exc:
                errors.append(f"{u[:8]}: {exc}")

        if not manuscripts and errors:
            return CheckResult(
                account_id=account.id,
                ok=False,
                message="Elsevier 接口请求失败：" + "; ".join(errors[:2]),
            )
        msg = f"已更新 {len(manuscripts)} 篇 Elsevier 稿件"
        if errors:
            msg += f"，{len(errors)} 篇查询失败"
        return CheckResult(account_id=account.id, ok=True, manuscripts=manuscripts, message=msg)


# ───────────────────────── OpenReview Public / Authenticated Notes ─────────────────────────

def parse_openreview_notes(notes: list[dict[str, Any]]) -> list[ParsedManuscript]:
    """Convert OpenReview API v2 submission notes into ParsedManuscript entries."""
    items: list[ParsedManuscript] = []
    for n in notes:
        content = n.get("content") or {}
        title_obj = content.get("title")
        title = clean_text(title_obj.get("value") if isinstance(title_obj, dict) else title_obj)
        venue_obj = content.get("venue")
        venue = clean_text(venue_obj.get("value") if isinstance(venue_obj, dict) else venue_obj)
        venueid_obj = content.get("venueid")
        venueid = clean_text(venueid_obj.get("value") if isinstance(venueid_obj, dict) else venueid_obj)
        forum_id = clean_text(n.get("forum") or n.get("id") or "")
        number = n.get("number")
        mid = f"#{number}" if number else forum_id[:10]

        raw_status = venue or venueid or "Under Review"
        journal = venueid.split("/")[0] if "/" in venueid else (venue or "OpenReview")

        cdate = n.get("cdate") or n.get("tcdate")
        mdate = n.get("mdate") or n.get("tmdate")
        sub_date = _epoch_ms_to_date(cdate)
        upd_date = _epoch_ms_to_date(mdate)
        if not title and not forum_id:
            continue
        items.append(
            ParsedManuscript(
                journal=journal,
                manuscript_id=mid,
                title=title or forum_id,
                raw_status=raw_status,
                submitted_date=sub_date,
                updated_date=upd_date,
                detail_url=f"https://openreview.net/forum?id={forum_id}" if forum_id else "",
            )
        )
    return items


def _epoch_ms_to_date(value: Any) -> str:
    if not value:
        return ""
    try:
        from datetime import datetime, timezone

        ts = float(value) / 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return ""


class OpenReviewAdapter(BasePortalAdapter):
    """Tracks conference submissions on OpenReview (ICLR, NeurIPS, ICML, etc.)."""

    meta = AdapterMeta(
        id="openreview",
        name="OpenReview 会议",
        publisher="OpenReview",
        section="conference",
        badge_text="OR",
        badge_color="#8C2D2D",
        summary="ICLR、NeurIPS、ICML、CoRL 等顶会，支持 Profile ID 或 Forum ID 直查",
        default_url="https://openreview.net/group?id=OpenReview.net/Author",
        supports_interactive_login=True,
        help_text="填写 OpenReview Profile ID（如 ~San_Zhang1）或 Forum ID 即可免登录查公开稿件。",
        fields=(
            AdapterField(
                key="author_profile_id",
                label="OpenReview Profile ID（选填）",
                placeholder="例如 ~San_Zhang1",
            ),
            AdapterField(
                key="forum_ids",
                label="指定 Forum ID（选填，每行一个）",
                placeholder="例如 AbCdEfGh12",
                multiline=True,
            ),
        ),
    )

    def check(
        self,
        account: PortalAccount,
        browser: BrowserSessionManager,
        *,
        headless: bool = True,
    ) -> CheckResult:
        author_id = clean_text(str(account.config.get("author_profile_id", "")))
        forum_raw = str(account.config.get("forum_ids", ""))
        forum_ids = [clean_text(x) for x in re.split(r"[\s,;]+", forum_raw) if clean_text(x)]
        if not author_id and not forum_ids:
            return CheckResult(
                account_id=account.id,
                ok=False,
                message="请填写 OpenReview Profile ID 或至少一个 Forum ID。",
            )

        notes: list[dict[str, Any]] = []
        errors: list[str] = []
        if author_id:
            qs = urllib.parse.urlencode({"content.authorids": author_id, "limit": 50})
            try:
                data = _http_get_json(f"https://api2.openreview.net/notes?{qs}")
                notes.extend(data.get("notes") or [])
            except Exception as exc:
                errors.append(str(exc))

        for fid in forum_ids:
            qs = urllib.parse.urlencode({"id": fid})
            try:
                data = _http_get_json(f"https://api2.openreview.net/notes?{qs}")
                notes.extend(data.get("notes") or [])
            except Exception as exc:
                errors.append(f"{fid}: {exc}")

        parsed = parse_openreview_notes(notes)
        if not parsed and errors:
            return CheckResult(
                account_id=account.id,
                ok=False,
                message="OpenReview 查询失败：" + "; ".join(errors[:2]),
            )
        return CheckResult(
            account_id=account.id,
            ok=True,
            manuscripts=parsed,
            message=f"已同步 {len(parsed)} 篇 OpenReview 稿件",
        )


# ───────────────────────── arXiv Preprint Version Monitor ─────────────────────────

def parse_arxiv_atom(xml_text: str) -> list[ParsedManuscript]:
    """Parse arXiv Atom API XML into ParsedManuscript records."""
    ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(xml_text)
    items: list[ParsedManuscript] = []
    for entry in root.findall("a:entry", ns):
        raw_id = clean_text(entry.findtext("a:id", "", ns))
        title = clean_text(entry.findtext("a:title", "", ns))
        published = normalize_date(entry.findtext("a:published", "", ns))
        updated = normalize_date(entry.findtext("a:updated", "", ns))
        comment = clean_text(entry.findtext("arxiv:comment", "", ns))
        journal_ref = clean_text(entry.findtext("arxiv:journal_ref", "", ns))
        short_id = raw_id.rsplit("/", 1)[-1] if "/" in raw_id else raw_id
        status_bits = [f"arXiv {short_id}"]
        if journal_ref:
            status_bits.append(f"Published: {journal_ref}")
        elif comment:
            status_bits.append(comment[:80])
        items.append(
            ParsedManuscript(
                journal="arXiv",
                manuscript_id=short_id,
                title=title or short_id,
                raw_status=" - ".join(status_bits),
                submitted_date=published,
                updated_date=updated,
                detail_url=raw_id,
            )
        )
    return items


class ArxivAdapter(BasePortalAdapter):
    """Monitors arXiv preprint version updates and publication references via official Atom API."""

    meta = AdapterMeta(
        id="arxiv",
        name="arXiv 预印本",
        publisher="arXiv",
        section="conference",
        badge_text="aX",
        badge_color="#B31B1B",
        summary="监测预印本版本号更新以及会议、期刊录用备注变化",
        default_url="https://arxiv.org/",
        supports_interactive_login=False,
        help_text="填写 arXiv 论文编号，例如 2501.01234，一行一个，完全免登录直查。",
        fields=(
            AdapterField(
                key="arxiv_ids",
                label="arXiv 编号（每行一个）",
                placeholder="例如：\n2501.01234\n2412.09876",
                multiline=True,
                required=True,
            ),
        ),
    )

    def check(
        self,
        account: PortalAccount,
        browser: BrowserSessionManager,
        *,
        headless: bool = True,
    ) -> CheckResult:
        raw = str(account.config.get("arxiv_ids", ""))
        ids = [clean_text(x) for x in re.split(r"[\s,;]+", raw) if clean_text(x)]
        if not ids:
            return CheckResult(account_id=account.id, ok=False, message="请填写至少一个 arXiv 编号。")
        url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"id_list": ",".join(ids)})
        try:
            xml_text = _http_get_text(url)
            items = parse_arxiv_atom(xml_text)
        except Exception as exc:
            return CheckResult(account_id=account.id, ok=False, message=f"arXiv 接口请求失败：{exc}")
        return CheckResult(account_id=account.id, ok=True, manuscripts=items, message=f"已更新 {len(items)} 篇 arXiv 记录")
