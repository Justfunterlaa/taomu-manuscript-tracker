"""Email notification engine supporting Resend HTTPS API and SMTP (SSL / STARTTLS)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from html import escape
import json
import re
import smtplib
import ssl
import threading
from typing import TYPE_CHECKING
import urllib.error
import urllib.request

from .. import APP_NAME_ZH, APP_VERSION
from .models import DeadlineAlert, StatusChange, StatusEvent
from .normalize import format_due_countdown

if TYPE_CHECKING:
    from .storage import TrackerStore

RESEND_API_URL = "https://api.resend.com/emails"
RESEND_DEFAULT_FROM = "Taomu Tracker <onboarding@resend.dev>"


@dataclass(frozen=True)
class SmtpPreset:
    id: str
    label: str
    host: str
    port: int
    use_ssl: bool
    hint: str


SMTP_PRESETS: tuple[SmtpPreset, ...] = (
    SmtpPreset(
        "qq",
        "QQ 邮箱 (smtp.qq.com : 465 SSL)",
        "smtp.qq.com",
        465,
        True,
        "请填写 QQ 邮箱设置中生成的 16 位 SMTP 授权码，而非 QQ 登录密码。",
    ),
    SmtpPreset(
        "163",
        "网易 163 邮箱 (smtp.163.com : 465 SSL)",
        "smtp.163.com",
        465,
        True,
        "请填写 163 邮箱 POP3/SMTP 授权码。",
    ),
    SmtpPreset(
        "gmail",
        "Gmail (smtp.gmail.com : 465 SSL)",
        "smtp.gmail.com",
        465,
        True,
        "需在 Google 账号开启两步验证后生成 16 位应用专用密码（App Password）。",
    ),
    SmtpPreset(
        "outlook",
        "Outlook / Office 365 (587 STARTTLS)",
        "smtp.office365.com",
        587,
        False,
        "使用 STARTTLS（587 端口），部分高校邮箱需开启 SMTP AUTH。",
    ),
    SmtpPreset("custom", "自定义 SMTP 服务器", "", 465, True, "手动填写高校或企业邮箱的 SMTP 服务器地址与端口。"),
)

SMTP_PRESET_MAP: dict[str, SmtpPreset] = {p.id: p for p in SMTP_PRESETS}


@dataclass
class EmailConfig:
    enabled: bool
    provider: str = "resend"  # "resend" | "smtp"
    # Resend fields
    resend_api_key: str = ""
    resend_from: str = RESEND_DEFAULT_FROM
    # SMTP fields
    smtp_host: str = ""
    smtp_port: int = 465
    use_ssl: bool = True
    sender: str = ""
    password: str = ""
    # Shared
    recipient: str = ""

    def is_ready(self) -> bool:
        if self.provider == "resend":
            return bool(self.resend_api_key.strip() and self.recipient.strip())
        return bool(self.smtp_host.strip() and self.sender.strip() and self.password and self.recipient.strip())


_JOURNAL_ABBREVS: dict[str, str] = {
    "ieee transactions on neural networks and learning systems": "IEEE TNNLS",
    "ieee transactions on industrial informatics": "IEEE TII",
    "ieee transactions on pattern analysis and machine intelligence": "IEEE TPAMI",
    "ieee transactions on fuzzy systems": "IEEE TFS",
    "ieee transactions on systems, man and cybernetics: systems": "IEEE TSMC",
    "ieee transactions on systems, man, and cybernetics: systems": "IEEE TSMC",
    "ieee transactions on robotics": "IEEE T-RO",
    "ieee transactions on automation science and engineering": "IEEE T-ASE",
    "ieee transactions on automatic control": "IEEE TAC",
    "ieee transactions on control systems technology": "IEEE TCST",
    "ieee transactions on cybernetics": "IEEE TCYB",
    "ieee transactions on image processing": "IEEE TIP",
    "ieee transactions on medical imaging": "IEEE TMI",
    "ieee transactions on industrial electronics": "IEEE TIE",
    "ieee transactions on power systems": "IEEE TPWRS",
    "ieee transactions on intelligent transportation systems": "IEEE T-ITS",
    "ieee transactions on multimedia": "IEEE TMM",
    "ieee transactions on circuits and systems for video technology": "IEEE TCSVT",
    "ieee transactions on visualization and computer graphics": "IEEE TVCG",
    "ieee transactions on mobile computing": "IEEE TMC",
    "ieee transactions on knowledge and data engineering": "IEEE TKDE",
    "ieee robotics and automation letters": "IEEE RA-L",
    "ieee control systems letters": "IEEE L-CSS",
    "ieee/caa journal of automatica sinica": "IEEE/CAA JAS",
    "ieee/asme transactions on mechatronics": "IEEE/ASME TMECH",
    "ieee internet of things journal": "IEEE IoTJ",
    "nature communications": "Nat. Commun.",
    "nature machine intelligence": "Nat. Mach. Intell.",
    "medical image analysis": "MedIA",
    "pattern recognition": "PR",
    "neural networks": "Neural Netw.",
    "applied energy": "Appl. Energy",
    "scientific reports": "Sci. Rep.",
    "advanced functional materials": "AFM",
    "advanced science": "Adv. Sci.",
}

_STOP_WORDS = {"on", "of", "and", "in", "for", "the", "to", "with", "a", "an", "&"}


def abbreviate_journal(journal: str, manuscript_id: str = "") -> str:
    """Convert verbose academic journal names into compact, recognizable abbreviations."""
    name = " ".join((journal or "").split()).strip()
    if not name:
        return "稿件"
    low = name.lower()
    if low in _JOURNAL_ABBREVS:
        return _JOURNAL_ABBREVS[low]
    if len(name) <= 18:
        return name

    # Heuristic for IEEE Transactions on ... / IEEE Journal of ...
    m = re.match(r"^ieee\s+transactions\s+on\s+(.+)$", name, re.IGNORECASE)
    if m:
        tail = re.sub(r"[^A-Za-z0-9\s]", " ", m.group(1))
        words = [w for w in tail.split() if w.lower() not in _STOP_WORDS]
        if words:
            acronym = "".join(w[0].upper() for w in words[:6])
            return f"IEEE T{acronym}"

    # Fallback: use clean uppercase prefix from manuscript ID when journal is long (e.g. TNNLS-2026-...)
    if manuscript_id:
        id_pref = re.match(r"^([A-Za-z]{2,8})[-_/]\d", manuscript_id.strip())
        if id_pref:
            code = id_pref.group(1).upper()
            return f"IEEE {code}" if low.startswith("ieee") else code

    return name[:22].rstrip() + "…"


def _format_local_date(iso_utc: str) -> str:
    if not iso_utc:
        return ""
    try:
        dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d")
    except Exception:
        return iso_utc[:10]


def _days_since(date_str: str, now_dt: datetime) -> int | None:
    """Compute elapsed days from a YYYY-MM-DD submission date to now_dt."""
    if not date_str or len(date_str) < 10:
        return None
    try:
        sub_d = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
        diff = (now_dt.date() - sub_d).days
        return diff if diff >= 0 else None
    except ValueError:
        return None


_STAGE_EMAIL_PRIORITY = {
    "accepted": 0,
    "revision": 1,
    "decision": 2,
    "under_review": 3,
    "editorial": 4,
    "submitted": 5,
    "rejected": 6,
    "withdrawn": 7,
    "unknown": 8,
}


def render_change_email_parts(
    changes: list[StatusChange],
    histories: dict[str, list[StatusEvent]] | None = None,
) -> tuple[str, str, str]:
    """Build compact subject, plain text, and structured HTML email with full manuscript metadata."""
    now_dt = datetime.now()
    now_str = now_dt.strftime("%Y-%m-%d %H:%M")
    histories = histories or {}
    changes = sorted(changes, key=lambda ch: _STAGE_EMAIL_PRIORITY.get(ch.manuscript.stage.value, 9))
    first = changes[0].manuscript
    first_short = abbreviate_journal(first.journal, first.manuscript_id)

    if len(changes) == 1:
        ch0 = changes[0]
        if ch0.is_new:
            subject = f"{first_short} 新稿件：{ch0.new_status}"
        elif ch0.old_status:
            subject = f"{first_short}：{ch0.old_status} → {ch0.new_status}"
        else:
            subject = f"{first_short}：{ch0.new_status}"
        days0 = _days_since(first.submitted_date, now_dt)
        due_pre = f"截稿 {first.due_date}" if first.due_date else ""
        bits = [
            b
            for b in (
                first.manuscript_id,
                due_pre,
                f"已投 {days0} 天" if days0 is not None else "",
                first.title,
            )
            if b
        ]
        preheader = "｜".join(bits)
    else:
        shorts = []
        for ch in changes:
            s = abbreviate_journal(ch.manuscript.journal, ch.manuscript.manuscript_id)
            if s not in shorts:
                shorts.append(s)
        joined = "、".join(shorts[:3]) + (" 等" if len(shorts) > 3 else "")
        subject = f"{len(changes)} 篇状态更新：{joined}"
        preheader = "；".join(
            f"{abbreviate_journal(c.manuscript.journal, c.manuscript.manuscript_id)} {c.new_status}"
            for c in changes[:3]
        )

    plain_lines = [preheader, ""]
    html_cards: list[str] = []

    for ch in changes:
        m = ch.manuscript
        short_j = abbreviate_journal(m.journal, m.manuscript_id)
        stage_txt = m.stage.label_bilingual
        sub_date = m.submitted_date or (m.first_seen_at[:10] if m.first_seen_at else "未记录")
        elapsed = _days_since(sub_date, now_dt)
        sub_display = f"{sub_date}（已历时 {elapsed} 天）" if elapsed is not None else sub_date
        review_summary = str((m.extra or {}).get("review_summary", "")).strip()

        if ch.is_new:
            trans_plain = f"新收录：{ch.new_status} ({stage_txt})"
            trans_html = (
                f"<span style='color:#166534;font-weight:700;'>新收录</span>"
                f"&nbsp;&nbsp;<strong style='color:#1E293B;font-size:15px;'>{escape(ch.new_status)}</strong>"
            )
        else:
            trans_plain = f"{ch.old_status} → {ch.new_status} ({stage_txt})"
            trans_html = (
                f"<span style='color:#64748B;text-decoration:line-through;'>{escape(ch.old_status)}</span>"
                f"&nbsp;&nbsp;<span style='color:#C85A3A;font-weight:700;'>&rarr;</span>&nbsp;&nbsp;"
                f"<strong style='color:#C85A3A;font-size:15px;'>{escape(ch.new_status)}</strong>"
            )

        # Plain-text block
        plain_lines.append(f"期刊 / 会议：{short_j}（{m.journal}）" if short_j != m.journal else f"期刊 / 会议：{m.journal}")
        plain_lines.append(f"论文题目：{m.title}")
        if m.manuscript_id:
            plain_lines.append(f"稿件编号：{m.manuscript_id}")
        plain_lines.append(f"初次投稿时间：{sub_display}")
        plain_lines.append(f"状态更新时间：{now_str}")
        due_display, due_days = format_due_countdown(m.due_date, now_dt) if m.due_date else ("", None)
        if due_display:
            plain_lines.append(f"回复截稿时间：{due_display}")
        plain_lines.append(f"状态变更：{trans_plain}")
        if review_summary:
            plain_lines.append(f"审稿进度：{review_summary}")
        if m.detail_url:
            plain_lines.append(f"详情链接：{m.detail_url}")

        # Structured metadata rows in HTML
        journal_html = (
            f"<strong>{escape(short_j)}</strong>"
            f"<span style='color:#64748B;font-size:12px;'> &nbsp;({escape(m.journal)})</span>"
            if short_j != m.journal
            else f"<strong>{escape(m.journal)}</strong>"
        )
        meta_rows = [
            ("期刊 / 会议", journal_html),
            ("稿件编号", escape(m.manuscript_id or "—")),
            ("初次投稿时间", escape(sub_display)),
            ("状态更新时间", escape(now_str)),
        ]
        if due_display:
            due_color = "#DC2626" if (due_days is not None and due_days <= 3) else "#C85A3A"
            meta_rows.append(
                (
                    "回复截稿时间",
                    f"<strong style='color:{due_color};'>{escape(due_display)}</strong>",
                )
            )
        if review_summary:
            meta_rows.append(("审稿人进度", f"<strong style='color:#1E4E79;'>{escape(review_summary)}</strong>"))

        meta_table_html = "".join(
            f"""
            <tr>
              <td style="padding:5px 10px 5px 0;width:104px;color:#64748B;font-size:12.5px;vertical-align:top;white-space:nowrap;">{label}</td>
              <td style="padding:5px 0;color:#1E293B;font-size:13px;vertical-align:top;">{val_html}</td>
            </tr>
            """
            for label, val_html in meta_rows
        )

        # Optional recent timeline (latest 4 transitions)
        ev_list = histories.get(m.uid) or []
        timeline_html = ""
        if ev_list:
            recent = ev_list[-4:]
            plain_lines.append("状态轨迹：")
            tl_items: list[str] = []
            for ev in recent:
                ts = _format_local_date(ev.detected_at)
                plain_lines.append(f"  - {ts} {ev.new_status}")
                tl_items.append(
                    f"<div style='font-size:12px;color:#475569;padding:2px 0;'>"
                    f"<span style='color:#94A3B8;font-family:Consolas,monospace;'>{escape(ts)}</span>"
                    f"&nbsp;&nbsp;{escape(ev.new_status)}</div>"
                )
            timeline_html = (
                "<div style='margin-top:12px;padding-top:10px;border-top:1px dashed #E2DDD4;'>"
                "<div style='font-size:12px;font-weight:700;color:#475569;margin-bottom:4px;'>状态轨迹</div>"
                + "".join(tl_items)
                + "</div>"
            )

        action_html = ""
        if m.detail_url and m.detail_url.startswith(("http://", "https://")):
            action_html = (
                "<div style='margin-top:14px;'>"
                f"<a href='{escape(m.detail_url)}' target='_blank' "
                "style='display:inline-block;background:#1E293B;color:#FFFFFF;text-decoration:none;"
                "padding:8px 16px;border-radius:8px;font-size:12.5px;font-weight:600;'>"
                "打开投稿系统查看详情 &rarr;</a></div>"
            )

        plain_lines.append("")
        html_cards.append(
            f"""
            <tr>
              <td style="padding:18px 20px;border-bottom:1px solid #ECE8E0;">
                <div style="font-size:16px;font-weight:700;color:#161C28;line-height:1.45;margin-bottom:12px;">
                  {escape(m.title)}
                </div>
                <div style="background:#FFF8F5;border:1px solid #F3D4C8;border-radius:10px;padding:10px 14px;margin-bottom:14px;">
                  <div style="font-size:11.5px;color:#9A3412;font-weight:600;margin-bottom:4px;">
                    状态变更：<span style="color:{m.stage.color_hex};">{escape(stage_txt)}</span>
                  </div>
                  <div style="font-size:14px;line-height:1.5;">{trans_html}</div>
                </div>
                <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">
                  {meta_table_html}
                </table>
                {timeline_html}
                {action_html}
              </td>
            </tr>
            """
        )

    preheader_html = (
        "<div style='display:none;font-size:1px;color:#F7F6F3;line-height:1px;"
        "max-height:0px;max-width:0px;opacity:0;overflow:hidden;'>"
        f"{escape(preheader)}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;"
        "</div>"
    )

    html_body = f"""<!doctype html>
<html>
<body style="margin:0;padding:20px;background:#F7F6F3;font-family:'Microsoft YaHei','Segoe UI',sans-serif;">
  {preheader_html}
  <table width="100%" cellpadding="0" cellspacing="0" style="max-width:640px;margin:0 auto;background:#FFFFFF;border:1px solid #E5E1D8;border-radius:12px;overflow:hidden;">
    <tr>
      <td style="background:#1E293B;color:#FFFFFF;padding:16px 20px;">
        <div style="font-size:16px;font-weight:700;line-height:1.4;">{escape(subject)}</div>
        <div style="font-size:12px;color:#CBD5E1;margin-top:4px;">{APP_NAME_ZH} &nbsp;|&nbsp; 更新时间：{now_str}</div>
      </td>
    </tr>
    {''.join(html_cards)}
    <tr>
      <td style="padding:12px 20px;font-size:11px;color:#94A3B8;background:#FAF9F6;line-height:1.7;">
        <div>本邮件由本机运行的 {APP_NAME_ZH} v{APP_VERSION} 自动检测并发送。</div>
        <div style="margin-top:4px;">
          赞助推荐：
          <a href="https://taomu.xyz" target="_blank" style="color:#2563EB;text-decoration:none;font-weight:600;">Taomu 海外API中转站 (taomu.xyz)</a>
          &nbsp;|&nbsp;
          <a href="https://aivideo.taomu.xyz" target="_blank" style="color:#2563EB;text-decoration:none;font-weight:600;">Taomu 视频生成网站 (aivideo.taomu.xyz)</a>
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, "\n".join(plain_lines), html_body


def build_change_email(changes: list[StatusChange], sender: str, recipient: str) -> EmailMessage:
    """Construct an EmailMessage for SMTP transport."""
    subject, plain_text, html_body = render_change_email_parts(changes)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender.strip()
    msg["To"] = recipient.strip()
    msg.set_content(plain_text)
    msg.add_alternative(html_body, subtype="html")
    return msg


def render_test_email_parts() -> tuple[str, str, str]:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    subject = f"[{APP_NAME_ZH}] 邮件提醒配置测试成功"
    plain = (
        f"你好！这是一封来自 {APP_NAME_ZH} v{APP_VERSION} 的测试邮件。\n"
        f"发送时间：{now_str}\n\n"
        "当你的投稿状态发生变更（如进入 Under Review、Decision in Process、Revision 或 Accepted）时，"
        "软件会自动向此邮箱发送提醒。"
    )
    html = f"""<!doctype html>
<html>
<body style="margin:0;padding:24px;background:#F7F6F3;font-family:'Microsoft YaHei','Segoe UI',sans-serif;">
  <div style="max-width:560px;margin:0 auto;background:#FFFFFF;border:1px solid #E5E1D8;border-radius:12px;overflow:hidden;">
    <div style="background:#1E293B;color:#FFFFFF;padding:18px 20px;font-size:16px;font-weight:700;">
      {APP_NAME_ZH} - 邮件提醒测试成功
    </div>
    <div style="padding:18px 20px;color:#334155;font-size:14px;line-height:1.7;">
      <p style="margin-top:0;">你好！这封邮件说明你的提醒通道已配置就绪。</p>
      <p>之后只要论文状态变动（例如进入 <strong>Under Review</strong>、<strong>Decision</strong>、<strong>Revision</strong> 或 <strong>Accepted</strong>），桃牧投稿追踪都会第一时间发送提醒到此邮箱。</p>
      <p style="font-size:12px;color:#94A3B8;margin-bottom:0;">发送时间：{now_str} | Taomu v{APP_VERSION}</p>
    </div>
  </div>
</body>
</html>"""
    return subject, plain, html


def send_via_resend(
    *,
    api_key: str,
    sender_from: str,
    recipient: str,
    subject: str,
    plain_text: str,
    html_body: str,
    timeout: int = 15,
) -> dict:
    """Send an email via Resend HTTPS API (free tier: 3,000 emails/month, 100/day)."""
    payload = {
        "from": (sender_from or RESEND_DEFAULT_FROM).strip(),
        "to": [r.strip() for r in recipient.split(",") if r.strip()],
        "subject": subject,
        "text": plain_text,
        "html": html_body,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        RESEND_API_URL,
        data=data,
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
            "User-Agent": f"TaomuManuscriptTracker/{APP_VERSION}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        detail = body
        try:
            detail = json.loads(body).get("message") or body
        except Exception:
            pass
        if exc.code == 403 and "onboarding@resend.dev" in (sender_from or RESEND_DEFAULT_FROM):
            raise RuntimeError(
                f"Resend 返回 403：{detail}（免费测试发件人 onboarding@resend.dev 仅允许发送到你注册 Resend 时使用的邮箱）"
            ) from exc
        raise RuntimeError(f"Resend 接口返回 HTTP {exc.code}：{detail}") from exc


def send_smtp_email(config: EmailConfig, msg: EmailMessage, timeout: int = 15) -> None:
    """Deliver an EmailMessage using configured SMTP SSL or STARTTLS."""
    if not config.is_ready():
        raise ValueError("邮件配置不完整，请填写 SMTP 服务器、发件邮箱、授权码与收件邮箱。")
    host = config.smtp_host.strip()
    port = int(config.smtp_port)
    ctx = ssl.create_default_context()
    if config.use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx) as server:
            server.login(config.sender.strip(), config.password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=timeout) as server:
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
            server.login(config.sender.strip(), config.password)
            server.send_message(msg)


def send_email(config: EmailConfig, subject: str, plain_text: str, html_body: str) -> None:
    """Unified dispatch across Resend HTTPS API and SMTP."""
    if not config.is_ready():
        if config.provider == "resend":
            raise ValueError("请填写 Resend API Key（re_ 开头）和收件邮箱。")
        raise ValueError("请填写 SMTP 服务器、发件邮箱、授权码和收件邮箱。")
    if config.provider == "resend":
        send_via_resend(
            api_key=config.resend_api_key,
            sender_from=config.resend_from or RESEND_DEFAULT_FROM,
            recipient=config.recipient,
            subject=subject,
            plain_text=plain_text,
            html_body=html_body,
        )
        return
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config.sender.strip()
    msg["To"] = config.recipient.strip()
    msg.set_content(plain_text)
    msg.add_alternative(html_body, subtype="html")
    send_smtp_email(config, msg)


def send_test_email(config: EmailConfig) -> None:
    subject, plain_text, html_body = render_test_email_parts()
    send_email(config, subject, plain_text, html_body)


def load_email_config(store: TrackerStore) -> EmailConfig:
    cfg = store.get_settings()
    return EmailConfig(
        enabled=bool(cfg.get("email_notify_enabled", False)),
        provider=str(cfg.get("email_provider", "resend")),
        resend_api_key=store.get_resend_api_key(),
        resend_from=str(cfg.get("resend_from", RESEND_DEFAULT_FROM)) or RESEND_DEFAULT_FROM,
        smtp_host=str(cfg.get("email_smtp_host", "")),
        smtp_port=int(cfg.get("email_smtp_port", 465)),
        use_ssl=bool(cfg.get("email_use_ssl", True)),
        sender=str(cfg.get("email_sender", "")),
        password=store.get_email_password(),
        recipient=str(cfg.get("email_recipient", "")),
    )


def send_changes_async(store: TrackerStore, changes: list[StatusChange]) -> None:
    """Dispatch a status-change notification email off the UI thread if email alerts are enabled."""
    if not changes:
        return
    config = load_email_config(store)
    if not config.enabled or not config.is_ready():
        return

    def _job() -> None:
        try:
            histories = {ch.manuscript.uid: store.get_history(ch.manuscript.uid) for ch in changes}
            subject, plain_text, html_body = render_change_email_parts(changes, histories=histories)
            send_email(config, subject, plain_text, html_body)
            via = "Resend" if config.provider == "resend" else "SMTP"
            store.add_log("info", "邮件提醒", f"已通过 {via} 向 {config.recipient} 发送 {len(changes)} 条状态更新邮件")
        except Exception as exc:
            store.add_log("error", "邮件提醒", f"状态提醒邮件发送失败：{exc}")

    threading.Thread(target=_job, daemon=True).start()


def render_deadline_alert_email_parts(
    alerts: list[DeadlineAlert],
    *,
    now_dt: datetime | None = None,
) -> tuple[str, str, str]:
    """Build urgent subject, plain text, and HTML email card for revision deadline alerts."""
    ref_dt = now_dt or datetime.now()
    now_str = ref_dt.strftime("%Y-%m-%d %H:%M")
    ordered = sorted(alerts, key=lambda a: a.days_left)
    first = ordered[0]
    first_short = abbreviate_journal(first.manuscript.journal, first.manuscript.manuscript_id)

    if len(ordered) == 1:
        if first.days_left < 0:
            subject = f"截稿超期预警（已超 {-first.days_left} 天）{first_short}：{first.manuscript.due_date}"
        elif first.days_left == 0:
            subject = f"今日截稿预警 {first_short}：{first.manuscript.due_date}"
        else:
            subject = f"截稿预警（剩 {first.days_left} 天）{first_short}：{first.manuscript.due_date}"
        bits = [
            b
            for b in (
                first.manuscript.manuscript_id,
                f"截稿 {first.due_display}",
                first.manuscript.title,
            )
            if b
        ]
        preheader = "｜".join(bits)
    else:
        shorts: list[str] = []
        for a in ordered:
            s = abbreviate_journal(a.manuscript.journal, a.manuscript.manuscript_id)
            if s not in shorts:
                shorts.append(s)
        joined = "、".join(shorts[:3]) + (" 等" if len(shorts) > 3 else "")
        subject = f"截稿预警：{len(ordered)} 篇稿件临近回复截稿（{joined}）"
        preheader = "；".join(
            f"{abbreviate_journal(a.manuscript.journal, a.manuscript.manuscript_id)} {a.due_display}"
            for a in ordered[:3]
        )

    header_bg = "#991B1B" if first.days_left <= 3 else "#B45309"
    plain_lines = [preheader, ""]
    html_cards: list[str] = []

    for a in ordered:
        m = a.manuscript
        short_j = abbreviate_journal(m.journal, m.manuscript_id)
        sub_date = m.submitted_date or (m.first_seen_at[:10] if m.first_seen_at else "未记录")
        elapsed = _days_since(sub_date, ref_dt)
        sub_display = f"{sub_date}（已历时 {elapsed} 天）" if elapsed is not None else sub_date

        if a.days_left < 0:
            urgency_title = f"已超过回复截稿时间 {-a.days_left} 天，请尽快联系编辑部或确认是否已提交！"
            box_bg, box_bd, box_fg = "#FEF2F2", "#FECACA", "#B91C1C"
        elif a.days_left == 0:
            urgency_title = "今天是回复截稿日，请务必在截止时间前完成提交！"
            box_bg, box_bd, box_fg = "#FEF2F2", "#FECACA", "#B91C1C"
        elif a.days_left <= 3:
            urgency_title = f"距离回复截稿仅剩 {a.days_left} 天，请抓紧最终核对与上传！"
            box_bg, box_bd, box_fg = "#FEF2F2", "#FECACA", "#B91C1C"
        else:
            urgency_title = f"距离回复截稿剩余 {a.days_left} 天，请合理安排返修与回复信进度。"
            box_bg, box_bd, box_fg = "#FFF7ED", "#FED7AA", "#C2410C"

        plain_lines.append(f"【{urgency_title}】")
        plain_lines.append(f"期刊 / 会议：{short_j}（{m.journal}）" if short_j != m.journal else f"期刊 / 会议：{m.journal}")
        plain_lines.append(f"论文题目：{m.title}")
        if m.manuscript_id:
            plain_lines.append(f"稿件编号：{m.manuscript_id}")
        plain_lines.append(f"当前状态：{m.raw_status}")
        plain_lines.append(f"回复截稿时间：{a.due_display}")
        plain_lines.append(f"初次投稿时间：{sub_display}")
        if m.detail_url:
            plain_lines.append(f"详情链接：{m.detail_url}")
        plain_lines.append("")

        journal_html = (
            f"<strong>{escape(short_j)}</strong>"
            f"<span style='color:#64748B;font-size:12px;'> &nbsp;({escape(m.journal)})</span>"
            if short_j != m.journal
            else f"<strong>{escape(m.journal)}</strong>"
        )
        meta_rows = [
            ("回复截稿时间", f"<strong style='color:{box_fg};font-size:14px;'>{escape(a.due_display)}</strong>"),
            ("期刊 / 会议", journal_html),
            ("稿件编号", escape(m.manuscript_id or "—")),
            ("当前状态", escape(f"{m.stage.label_zh} ({m.raw_status})")),
            ("初次投稿时间", escape(sub_display)),
        ]
        meta_table_html = "".join(
            f"""
            <tr>
              <td style="padding:5px 10px 5px 0;width:104px;color:#64748B;font-size:12.5px;vertical-align:top;white-space:nowrap;">{label}</td>
              <td style="padding:5px 0;color:#1E293B;font-size:13px;vertical-align:top;">{val_html}</td>
            </tr>
            """
            for label, val_html in meta_rows
        )

        action_html = ""
        if m.detail_url and m.detail_url.startswith(("http://", "https://")):
            action_html = (
                "<div style='margin-top:14px;'>"
                f"<a href='{escape(m.detail_url)}' target='_blank' "
                "style='display:inline-block;background:#1E293B;color:#FFFFFF;text-decoration:none;"
                "padding:8px 16px;border-radius:8px;font-size:12.5px;font-weight:600;'>"
                "打开投稿系统提交返修 &rarr;</a></div>"
            )

        html_cards.append(
            f"""
            <tr>
              <td style="padding:18px 20px;border-bottom:1px solid #ECE8DF;">
                <div style="font-size:15px;font-weight:700;color:#0F172A;line-height:1.45;margin-bottom:10px;">
                  {escape(m.title)}
                </div>
                <div style="background:{box_bg};border:1px solid {box_bd};border-radius:8px;padding:10px 14px;margin-bottom:12px;">
                  <div style="font-size:13px;color:{box_fg};font-weight:700;">
                    {escape(urgency_title)}
                  </div>
                  <div style="font-size:12px;color:#475569;margin-top:4px;">
                    截止时间：<strong>{escape(a.due_display)}</strong>
                  </div>
                </div>
                <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">
                  {meta_table_html}
                </table>
                {action_html}
              </td>
            </tr>
            """
        )

    preheader_html = (
        "<div style='display:none;font-size:1px;color:#F7F6F3;line-height:1px;"
        "max-height:0px;max-width:0px;opacity:0;overflow:hidden;'>"
        f"{escape(preheader)}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;"
        "</div>"
    )
    html_body = f"""<!doctype html>
<html>
<body style="margin:0;padding:20px;background:#F7F6F3;font-family:'Microsoft YaHei','Segoe UI',sans-serif;">
  {preheader_html}
  <table width="100%" cellpadding="0" cellspacing="0" style="max-width:640px;margin:0 auto;background:#FFFFFF;border:1px solid #E5E1D8;border-radius:12px;overflow:hidden;">
    <tr>
      <td style="background:{header_bg};color:#FFFFFF;padding:16px 20px;">
        <div style="font-size:16px;font-weight:700;line-height:1.4;">{escape(subject)}</div>
        <div style="font-size:12px;color:#FDE68A;margin-top:4px;">{APP_NAME_ZH} &nbsp;|&nbsp; 预警时间：{now_str}</div>
      </td>
    </tr>
    {''.join(html_cards)}
    <tr>
      <td style="padding:12px 20px;font-size:11px;color:#94A3B8;background:#FAF9F6;line-height:1.7;">
        <div>本邮件由本机运行的 {APP_NAME_ZH} v{APP_VERSION} 自动触发截稿预警并发送。</div>
        <div style="margin-top:4px;">
          赞助推荐：
          <a href="https://taomu.xyz" target="_blank" style="color:#2563EB;text-decoration:none;font-weight:600;">Taomu 海外API中转站 (taomu.xyz)</a>
          &nbsp;|&nbsp;
          <a href="https://aivideo.taomu.xyz" target="_blank" style="color:#2563EB;text-decoration:none;font-weight:600;">Taomu 视频生成网站 (aivideo.taomu.xyz)</a>
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, "\n".join(plain_lines), html_body


def send_deadline_alerts_async(store: TrackerStore, alerts: list[DeadlineAlert]) -> None:
    """Dispatch a revision deadline warning email off the UI thread if email alerts are enabled."""
    if not alerts:
        return
    config = load_email_config(store)
    if not config.enabled or not config.is_ready():
        return

    def _job() -> None:
        try:
            subject, plain_text, html_body = render_deadline_alert_email_parts(alerts)
            send_email(config, subject, plain_text, html_body)
            via = "Resend" if config.provider == "resend" else "SMTP"
            store.add_log("info", "截稿预警", f"已通过 {via} 向 {config.recipient} 发送 {len(alerts)} 条返修截稿预警邮件")
        except Exception as exc:
            store.add_log("error", "截稿预警", f"返修截稿预警邮件发送失败：{exc}")

    threading.Thread(target=_job, daemon=True).start()
