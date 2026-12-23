"""SQLite storage layer for accounts, manuscripts, timelines, settings, and activity logs."""

from __future__ import annotations

import json
import pathlib
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from .crypto import SecretVault, open_backup, seal_backup
from .models import (
    CheckResult,
    DeadlineAlert,
    ManuscriptRecord,
    ParsedManuscript,
    PortalAccount,
    Stage,
    StatusChange,
    StatusEvent,
)
from .normalize import (
    build_manuscript_uid,
    classify_stage,
    clean_text,
    format_due_countdown,
    is_boilerplate_text,
    normalize_date,
    normalize_due_date,
    normalize_status_text,
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "poll_interval_minutes": 60,
    "check_on_startup": True,
    "due_alert_enabled": True,
    "due_alert_days": 7,
    "notify_enabled": True,
    "minimize_to_tray": True,
    "theme": "light",
    "language": "zh",
    "browser_channel": "auto",
    "headless_poll": False,
    "email_notify_enabled": False,
    "email_provider": "resend",
    "resend_from": "Taomu Tracker <onboarding@resend.dev>",
    "resend_api_key_enc": "",
    "email_preset": "qq",
    "email_smtp_host": "smtp.qq.com",
    "email_smtp_port": 465,
    "email_use_ssl": True,
    "email_sender": "",
    "email_recipient": "",
    "email_password_enc": "",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TrackerStore:
    """Thread-safe SQLite repository with transparent local credential encryption."""

    def __init__(self, db_file: pathlib.Path, vault: SecretVault) -> None:
        self._db_file = db_file
        self._vault = vault
        self._lock = threading.RLock()
        self._db_file.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._db_file, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY,
                    adapter_id TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    portal_url TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL DEFAULT '',
                    password_enc TEXT NOT NULL DEFAULT '',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_checked_at TEXT NOT NULL DEFAULT '',
                    last_ok_at TEXT NOT NULL DEFAULT '',
                    last_status TEXT NOT NULL DEFAULT 'idle',
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS manuscripts (
                    uid TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    adapter_id TEXT NOT NULL,
                    journal TEXT NOT NULL,
                    manuscript_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    raw_status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    submitted_date TEXT NOT NULL DEFAULT '',
                    updated_date TEXT NOT NULL DEFAULT '',
                    due_date TEXT NOT NULL DEFAULT '',
                    detail_url TEXT NOT NULL DEFAULT '',
                    extra_json TEXT NOT NULL DEFAULT '{}',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    status_changed_at TEXT NOT NULL,
                    unseen INTEGER NOT NULL DEFAULT 0,
                    archived INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS status_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    manuscript_uid TEXT NOT NULL,
                    old_status TEXT NOT NULL DEFAULT '',
                    new_status TEXT NOT NULL,
                    new_stage TEXT NOT NULL,
                    detected_at TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (manuscript_uid) REFERENCES manuscripts(uid) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS activity_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    level TEXT NOT NULL,
                    source TEXT NOT NULL,
                    message TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS deadline_alerts (
                    manuscript_uid TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    milestone TEXT NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (manuscript_uid, due_date, milestone),
                    FOREIGN KEY (manuscript_uid) REFERENCES manuscripts(uid) ON DELETE CASCADE
                );
                """
            )
            # Non-destructive schema migration for databases created prior to v1.6.0
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(manuscripts)").fetchall()}
            if "due_date" not in cols:
                conn.execute("ALTER TABLE manuscripts ADD COLUMN due_date TEXT NOT NULL DEFAULT ''")

    # ───────────────────────── Settings ─────────────────────────

    def get_settings(self) -> dict[str, Any]:
        result = dict(DEFAULT_SETTINGS)
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
            for row in rows:
                try:
                    result[row["key"]] = json.loads(row["value_json"])
                except json.JSONDecodeError:
                    continue
        return result

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            for k, v in patch.items():
                if k in DEFAULT_SETTINGS:
                    conn.execute(
                        "INSERT INTO settings(key, value_json) VALUES(?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                        (k, json.dumps(v, ensure_ascii=False)),
                    )
        return self.get_settings()

    def get_email_password(self) -> str:
        enc = str(self.get_settings().get("email_password_enc", ""))
        if not enc:
            return ""
        try:
            return self._vault.decrypt_str(enc)
        except Exception:
            return ""

    def set_email_password(self, password: str) -> None:
        token = self._vault.encrypt_str(password) if password else ""
        self.save_settings({"email_password_enc": token})

    def get_resend_api_key(self) -> str:
        enc = str(self.get_settings().get("resend_api_key_enc", ""))
        if not enc:
            return ""
        try:
            return self._vault.decrypt_str(enc)
        except Exception:
            return ""

    def set_resend_api_key(self, api_key: str) -> None:
        token = self._vault.encrypt_str(api_key) if api_key else ""
        self.save_settings({"resend_api_key_enc": token})

    # ───────────────────────── Accounts ─────────────────────────

    def list_accounts(self, include_secrets: bool = False) -> list[PortalAccount]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM accounts ORDER BY created_at ASC, display_name ASC"
            ).fetchall()
        return [self._row_to_account(r, include_secrets=include_secrets) for r in rows]

    def get_account(self, account_id: str, include_secrets: bool = False) -> PortalAccount | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            return None
        return self._row_to_account(row, include_secrets=include_secrets)

    def _row_to_account(self, row: sqlite3.Row, include_secrets: bool) -> PortalAccount:
        password = ""
        if include_secrets and row["password_enc"]:
            try:
                password = self._vault.decrypt_str(row["password_enc"])
            except Exception:
                password = ""
        try:
            cfg = json.loads(row["config_json"] or "{}")
        except json.JSONDecodeError:
            cfg = {}
        return PortalAccount(
            id=row["id"],
            adapter_id=row["adapter_id"],
            display_name=row["display_name"],
            portal_url=row["portal_url"],
            username=row["username"],
            password=password,
            config=cfg,
            enabled=bool(row["enabled"]),
            last_checked_at=row["last_checked_at"],
            last_ok_at=row["last_ok_at"],
            last_status=row["last_status"],
            last_error=row["last_error"],
            created_at=row["created_at"],
        )

    def upsert_account(
        self,
        *,
        adapter_id: str,
        display_name: str,
        portal_url: str = "",
        username: str = "",
        password: str | None = None,
        config: dict[str, Any] | None = None,
        enabled: bool = True,
        account_id: str | None = None,
    ) -> PortalAccount:
        now = utc_now_iso()
        aid = account_id or f"acc_{uuid.uuid4().hex[:12]}"
        cfg_json = json.dumps(config or {}, ensure_ascii=False)
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT password_enc, created_at FROM accounts WHERE id = ?", (aid,)
            ).fetchone()
            if existing is None:
                pwd_enc = self._vault.encrypt_str(password or "") if password else ""
                conn.execute(
                    """
                    INSERT INTO accounts(
                        id, adapter_id, display_name, portal_url, username, password_enc,
                        config_json, enabled, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        aid,
                        adapter_id,
                        clean_text(display_name) or adapter_id,
                        portal_url.strip(),
                        username.strip(),
                        pwd_enc,
                        cfg_json,
                        1 if enabled else 0,
                        now,
                    ),
                )
            else:
                if password is None:
                    pwd_enc = existing["password_enc"]
                elif password == "":
                    pwd_enc = ""
                else:
                    pwd_enc = self._vault.encrypt_str(password)
                conn.execute(
                    """
                    UPDATE accounts
                    SET adapter_id = ?, display_name = ?, portal_url = ?, username = ?,
                        password_enc = ?, config_json = ?, enabled = ?
                    WHERE id = ?
                    """,
                    (
                        adapter_id,
                        clean_text(display_name) or adapter_id,
                        portal_url.strip(),
                        username.strip(),
                        pwd_enc,
                        cfg_json,
                        1 if enabled else 0,
                        aid,
                    ),
                )
        account = self.get_account(aid, include_secrets=False)
        assert account is not None
        return account

    def delete_account(self, account_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))

    def update_account_status(
        self,
        account_id: str,
        *,
        status: str,
        error: str = "",
        mark_ok: bool = False,
    ) -> None:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            if mark_ok:
                conn.execute(
                    """
                    UPDATE accounts
                    SET last_checked_at = ?, last_ok_at = ?, last_status = ?, last_error = ?
                    WHERE id = ?
                    """,
                    (now, now, status, error, account_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE accounts
                    SET last_checked_at = ?, last_status = ?, last_error = ?
                    WHERE id = ?
                    """,
                    (now, status, error, account_id),
                )

    # ───────────────────────── Manuscripts & Diffing ─────────────────────────

    def list_manuscripts(self, include_archived: bool = False) -> list[ManuscriptRecord]:
        sql = "SELECT * FROM manuscripts"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY unseen DESC, status_changed_at DESC, journal ASC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_manuscript(r) for r in rows]

    def get_manuscript(self, uid: str) -> ManuscriptRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM manuscripts WHERE uid = ?", (uid,)).fetchone()
        return self._row_to_manuscript(row) if row else None

    def get_history(self, uid: str) -> list[StatusEvent]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM status_history WHERE manuscript_uid = ? ORDER BY detected_at ASC, id ASC",
                (uid,),
            ).fetchall()
        return [
            StatusEvent(
                id=r["id"],
                manuscript_uid=r["manuscript_uid"],
                old_status=r["old_status"],
                new_status=r["new_status"],
                new_stage=Stage(r["new_stage"]) if r["new_stage"] in Stage._value2member_map_ else Stage.UNKNOWN,
                detected_at=r["detected_at"],
                note=r["note"],
            )
            for r in rows
        ]

    def _row_to_manuscript(self, row: sqlite3.Row) -> ManuscriptRecord:
        try:
            extra = json.loads(row["extra_json"] or "{}")
        except json.JSONDecodeError:
            extra = {}
        raw_stage = row["stage"]
        stage = Stage(raw_stage) if raw_stage in Stage._value2member_map_ else Stage.UNKNOWN
        return ManuscriptRecord(
            uid=row["uid"],
            account_id=row["account_id"],
            adapter_id=row["adapter_id"],
            journal=row["journal"],
            manuscript_id=row["manuscript_id"],
            title=row["title"],
            raw_status=row["raw_status"],
            stage=stage,
            submitted_date=row["submitted_date"],
            updated_date=row["updated_date"],
            due_date=row["due_date"] if "due_date" in row.keys() else "",
            detail_url=row["detail_url"],
            extra=extra,
            first_seen_at=row["first_seen_at"],
            last_seen_at=row["last_seen_at"],
            status_changed_at=row["status_changed_at"],
            unseen=bool(row["unseen"]),
            archived=bool(row["archived"]),
        )

    def apply_check_result(self, result: CheckResult) -> list[StatusChange]:
        """Persist parsed manuscripts for an account and return newly detected status changes."""
        account = self.get_account(result.account_id)
        if account is None:
            return []

        if not result.ok:
            status_code = "needs_login" if result.needs_login else "error"
            self.update_account_status(
                result.account_id,
                status=status_code,
                error=result.message,
                mark_ok=False,
            )
            self.add_log("warn" if result.needs_login else "error", account.display_name, result.message)
            return []

        now = utc_now_iso()
        is_first_sync = not bool(account.last_ok_at)
        changes: list[StatusChange] = []

        with self._lock, self._connect() as conn:
            for item in result.manuscripts:
                journal = clean_text(item.journal) or account.display_name
                mid = clean_text(item.manuscript_id)
                title = clean_text(item.title) or mid or "Untitled Manuscript"
                raw_status = normalize_status_text(item.raw_status) or "Unknown"
                # Reject obvious portal boilerplate rows (e.g. "Submission overview" / help copy)
                if is_boilerplate_text(raw_status) or (not mid and is_boilerplate_text(title)):
                    continue
                stage = classify_stage(raw_status)
                sub_date = normalize_date(item.submitted_date)
                upd_date = normalize_date(item.updated_date)
                due_date = normalize_due_date(item.due_date)
                uid = build_manuscript_uid(account.id, mid, title)
                extra_json = json.dumps(item.extra or {}, ensure_ascii=False)

                existing = conn.execute(
                    "SELECT * FROM manuscripts WHERE uid = ?", (uid,)
                ).fetchone()

                if existing is None:
                    if is_boilerplate_text(title):
                        continue
                    unseen_flag = 0 if is_first_sync else 1
                    conn.execute(
                        """
                        INSERT INTO manuscripts(
                            uid, account_id, adapter_id, journal, manuscript_id, title,
                            raw_status, stage, submitted_date, updated_date, due_date, detail_url,
                            extra_json, first_seen_at, last_seen_at, status_changed_at, unseen, archived
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                        """,
                        (
                            uid,
                            account.id,
                            account.adapter_id,
                            journal,
                            mid,
                            title,
                            raw_status,
                            stage.value,
                            sub_date,
                            upd_date,
                            due_date,
                            item.detail_url.strip(),
                            extra_json,
                            now,
                            now,
                            now,
                            unseen_flag,
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO status_history(manuscript_uid, old_status, new_status, new_stage, detected_at, note)
                        VALUES (?, '', ?, ?, ?, ?)
                        """,
                        (uid, raw_status, stage.value, now, "initial" if is_first_sync else "discovered"),
                    )
                    if not is_first_sync:
                        rec = self._row_to_manuscript(
                            conn.execute("SELECT * FROM manuscripts WHERE uid = ?", (uid,)).fetchone()
                        )
                        changes.append(StatusChange(manuscript=rec, old_status="", new_status=raw_status, is_new=True))
                else:
                    # Preserve richer existing metadata if a fallback scrape returned generic portal labels or helper copy.
                    if journal == account.display_name and existing["journal"] and existing["journal"] != account.display_name:
                        journal = existing["journal"]
                    if is_boilerplate_text(title) and existing["title"] and not is_boilerplate_text(existing["title"]):
                        title = existing["title"]

                    old_status = existing["raw_status"]
                    changed = normalize_status_text(old_status).lower() != raw_status.lower()
                    new_changed_at = now if changed else existing["status_changed_at"]
                    unseen_flag = 1 if changed else existing["unseen"]
                    existing_due = existing["due_date"] if "due_date" in existing.keys() else ""
                    if due_date:
                        final_due = due_date
                    elif stage == Stage.REVISION:
                        final_due = existing_due
                    else:
                        final_due = ""
                    conn.execute(
                        """
                        UPDATE manuscripts
                        SET journal = ?, manuscript_id = ?, title = ?, raw_status = ?, stage = ?,
                            submitted_date = CASE WHEN ? != '' THEN ? ELSE submitted_date END,
                            updated_date = CASE WHEN ? != '' THEN ? ELSE updated_date END,
                            due_date = ?,
                            detail_url = CASE WHEN ? != '' THEN ? ELSE detail_url END,
                            extra_json = ?, last_seen_at = ?, status_changed_at = ?, unseen = ?
                        WHERE uid = ?
                        """,
                        (
                            journal,
                            mid or existing["manuscript_id"],
                            title,
                            raw_status,
                            stage.value,
                            sub_date,
                            sub_date,
                            upd_date,
                            upd_date,
                            final_due,
                            item.detail_url.strip(),
                            item.detail_url.strip(),
                            extra_json,
                            now,
                            new_changed_at,
                            unseen_flag,
                            uid,
                        ),
                    )
                    if changed:
                        conn.execute(
                            """
                            INSERT INTO status_history(manuscript_uid, old_status, new_status, new_stage, detected_at, note)
                            VALUES (?, ?, ?, ?, ?, 'status_changed')
                            """,
                            (uid, old_status, raw_status, stage.value, now),
                        )
                        rec = self._row_to_manuscript(
                            conn.execute("SELECT * FROM manuscripts WHERE uid = ?", (uid,)).fetchone()
                        )
                        changes.append(
                            StatusChange(manuscript=rec, old_status=old_status, new_status=raw_status, is_new=False)
                        )

        self.update_account_status(result.account_id, status="ok", error="", mark_ok=True)
        summary = result.message or f"同步完成，共识别 {len(result.manuscripts)} 篇稿件"
        self.add_log("info", account.display_name, summary)
        return changes

    def add_manual_manuscript(
        self,
        *,
        journal: str,
        manuscript_id: str,
        title: str,
        raw_status: str,
        submitted_date: str = "",
        due_date: str = "",
        detail_url: str = "",
    ) -> ManuscriptRecord:
        """Create or update a manually tracked manuscript under the built-in manual account."""
        manual_id = "acc_manual_local"
        if self.get_account(manual_id) is None:
            self.upsert_account(
                account_id=manual_id,
                adapter_id="manual",
                display_name="手动记录",
                enabled=False,
            )
            self.update_account_status(manual_id, status="ok", mark_ok=True)
        parsed = ParsedManuscript(
            journal=journal,
            manuscript_id=manuscript_id,
            title=title,
            raw_status=raw_status,
            submitted_date=submitted_date,
            updated_date=datetime.now().strftime("%Y-%m-%d"),
            due_date=due_date,
            detail_url=detail_url,
        )
        self.apply_check_result(CheckResult(account_id=manual_id, ok=True, manuscripts=[parsed], message="手动添加稿件"))
        uid = build_manuscript_uid(manual_id, clean_text(manuscript_id), clean_text(title) or clean_text(manuscript_id))
        rec = self.get_manuscript(uid)
        assert rec is not None
        return rec

    def update_manuscript_due_date(self, uid: str, due_date: str) -> None:
        """Allow manually setting or clearing a manuscript's revision due date."""
        norm = normalize_due_date(due_date)
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE manuscripts SET due_date = ? WHERE uid = ?", (norm, uid))

    def collect_pending_deadline_alerts(
        self,
        *,
        now_dt: datetime | None = None,
        mark_sent: bool = True,
    ) -> list[DeadlineAlert]:
        """
        Evaluate active manuscripts with due_date against due_alert_days (default 7 days).
        Triggers once on entering the N-day warning window, then at 3 days, 1 day, due day,
        and once if overdue (within 3 days), deduplicated per (uid, due_date, milestone) and per day.
        """
        cfg = self.get_settings()
        if not cfg.get("due_alert_enabled", True):
            return []
        threshold = max(1, min(30, int(cfg.get("due_alert_days", 7))))
        ref_dt = now_dt or datetime.now()
        today_local = ref_dt.strftime("%Y-%m-%d")
        now_iso = (
            ref_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if now_dt is not None
            else utc_now_iso()
        )

        records = self.list_manuscripts(include_archived=False)
        alerts: list[DeadlineAlert] = []
        with self._lock, self._connect() as conn:
            for m in records:
                if not m.stage.is_active or not m.due_date:
                    continue
                due_display, days_left = format_due_countdown(m.due_date, ref_dt)
                if days_left is None or days_left > threshold or days_left < -3:
                    continue

                if days_left < 0:
                    milestone = "overdue"
                elif days_left == 0:
                    milestone = "day_0"
                elif days_left == 1:
                    milestone = "day_1"
                elif days_left <= 3 and threshold >= 3:
                    milestone = "day_3"
                else:
                    milestone = f"window_{threshold}d"

                existing_rows = conn.execute(
                    "SELECT milestone, sent_at FROM deadline_alerts WHERE manuscript_uid = ? AND due_date = ?",
                    (m.uid, m.due_date),
                ).fetchall()
                sent_milestones = {r["milestone"] for r in existing_rows}
                if milestone in sent_milestones:
                    continue

                # Avoid firing twice on the exact same calendar date if user tweaks threshold settings
                already_today = False
                for r in existing_rows:
                    try:
                        sent_local = (
                            datetime.fromisoformat(r["sent_at"].replace("Z", "+00:00"))
                            .astimezone()
                            .strftime("%Y-%m-%d")
                        )
                    except Exception:
                        sent_local = r["sent_at"][:10]
                    if sent_local == today_local:
                        already_today = True
                        break
                if already_today:
                    continue

                alerts.append(
                    DeadlineAlert(
                        manuscript=m,
                        days_left=days_left,
                        due_display=due_display,
                        milestone=milestone,
                    )
                )
                if mark_sent:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO deadline_alerts(manuscript_uid, due_date, milestone, sent_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (m.uid, m.due_date, milestone, now_iso),
                    )
        alerts.sort(key=lambda a: a.days_left)
        return alerts

    def update_manual_status(self, uid: str, new_status: str) -> ManuscriptRecord | None:
        """Update status of an existing manuscript manually and log the timeline event."""
        rec = self.get_manuscript(uid)
        if rec is None:
            return None
        cleaned = clean_text(new_status)
        if not cleaned or cleaned == rec.raw_status:
            return rec
        now = utc_now_iso()
        stage = classify_stage(cleaned)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE manuscripts
                SET raw_status = ?, stage = ?, updated_date = ?, status_changed_at = ?, last_seen_at = ?
                WHERE uid = ?
                """,
                (cleaned, stage.value, datetime.now().strftime("%Y-%m-%d"), now, now, uid),
            )
            conn.execute(
                """
                INSERT INTO status_history(manuscript_uid, old_status, new_status, new_stage, detected_at, note)
                VALUES (?, ?, ?, ?, ?, 'manual_update')
                """,
                (uid, rec.raw_status, cleaned, stage.value, now),
            )
        return self.get_manuscript(uid)

    def mark_seen(self, uid: str | None = None) -> None:
        with self._lock, self._connect() as conn:
            if uid:
                conn.execute("UPDATE manuscripts SET unseen = 0 WHERE uid = ?", (uid,))
            else:
                conn.execute("UPDATE manuscripts SET unseen = 0 WHERE unseen = 1")

    def delete_manuscript(self, uid: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM manuscripts WHERE uid = ?", (uid,))

    # ───────────────────────── Activity Logs ─────────────────────────

    def add_log(self, level: str, source: str, message: str) -> None:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO activity_logs(created_at, level, source, message) VALUES(?, ?, ?, ?)",
                (now, level, source[:80], message[:1000]),
            )
            conn.execute(
                "DELETE FROM activity_logs WHERE id NOT IN ("
                "SELECT id FROM activity_logs ORDER BY id DESC LIMIT 300)"
            )

    def list_logs(self, limit: int = 120) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, level, source, message FROM activity_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ───────────────────────── Export & Encrypted Backup ─────────────────────────

    def export_markdown(self) -> str:
        """Render all tracked manuscripts and timelines into a clean Markdown report."""
        records = self.list_manuscripts(include_archived=False)
        lines: list[str] = [
            "# 桃牧投稿追踪记录",
            "",
            f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "",
        ]
        if not records:
            lines.append("暂无投稿记录。")
            return "\n".join(lines)

        grouped: dict[str, list[ManuscriptRecord]] = {}
        for r in records:
            grouped.setdefault(r.journal, []).append(r)

        for journal, items in sorted(grouped.items(), key=lambda kv: kv[0].lower()):
            lines.append(f"## {journal}")
            lines.append("")
            for m in items:
                id_part = f" [{m.manuscript_id}]" if m.manuscript_id else ""
                lines.append(f"### {m.title}{id_part}")
                lines.append("")
                lines.append(f"- 当前阶段：{m.stage.label_zh}")
                lines.append(f"- 原始状态：{m.raw_status}")
                if m.submitted_date:
                    lines.append(f"- 投稿日期：{m.submitted_date}")
                if m.due_date:
                    lines.append(f"- 回复截稿时间：{m.due_date}")
                if m.updated_date:
                    lines.append(f"- 最近更新：{m.updated_date}")
                if m.detail_url:
                    lines.append(f"- 链接：{m.detail_url}")
                events = self.get_history(m.uid)
                if events:
                    lines.append("- 状态时间线：")
                    for ev in events:
                        ts = ev.detected_at[:16].replace("T", " ")
                        if ev.old_status:
                            lines.append(f"  - {ts}: {ev.old_status} -> {ev.new_status}")
                        else:
                            lines.append(f"  - {ts}: {ev.new_status}")
                lines.append("")
        return "\n".join(lines).strip() + "\n"

    def export_encrypted_backup(self, password: str) -> str:
        accounts = self.list_accounts(include_secrets=True)
        manuscripts = self.list_manuscripts(include_archived=True)
        histories = {m.uid: [vars(e) for e in self.get_history(m.uid)] for m in manuscripts}
        payload = {
            "exported_at": utc_now_iso(),
            "settings": self.get_settings(),
            "accounts": [
                {
                    "id": a.id,
                    "adapter_id": a.adapter_id,
                    "display_name": a.display_name,
                    "portal_url": a.portal_url,
                    "username": a.username,
                    "password": a.password,
                    "config": a.config,
                    "enabled": a.enabled,
                }
                for a in accounts
            ],
            "manuscripts": [
                {
                    "uid": m.uid,
                    "account_id": m.account_id,
                    "adapter_id": m.adapter_id,
                    "journal": m.journal,
                    "manuscript_id": m.manuscript_id,
                    "title": m.title,
                    "raw_status": m.raw_status,
                    "stage": m.stage.value,
                    "submitted_date": m.submitted_date,
                    "updated_date": m.updated_date,
                    "due_date": m.due_date,
                    "detail_url": m.detail_url,
                    "extra": m.extra,
                    "first_seen_at": m.first_seen_at,
                    "last_seen_at": m.last_seen_at,
                    "status_changed_at": m.status_changed_at,
                    "archived": m.archived,
                }
                for m in manuscripts
            ],
            "histories": histories,
        }
        return seal_backup(payload, password)

    def import_encrypted_backup(self, text: str, password: str) -> tuple[int, int]:
        """Decrypt and merge accounts and manuscripts from a Taomu backup file."""
        data = open_backup(text, password)
        if isinstance(data.get("settings"), dict):
            self.save_settings(data["settings"])

        acc_count = 0
        for a in data.get("accounts", []):
            self.upsert_account(
                account_id=a.get("id"),
                adapter_id=a.get("adapter_id", "generic_web"),
                display_name=a.get("display_name", "Restored Portal"),
                portal_url=a.get("portal_url", ""),
                username=a.get("username", ""),
                password=a.get("password", ""),
                config=a.get("config") or {},
                enabled=bool(a.get("enabled", True)),
            )
            acc_count += 1

        ms_count = 0
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            for m in data.get("manuscripts", []):
                uid = m["uid"]
                exists = conn.execute("SELECT 1 FROM manuscripts WHERE uid = ?", (uid,)).fetchone()
                if exists:
                    continue
                conn.execute(
                    """
                    INSERT INTO manuscripts(
                        uid, account_id, adapter_id, journal, manuscript_id, title,
                        raw_status, stage, submitted_date, updated_date, due_date, detail_url,
                        extra_json, first_seen_at, last_seen_at, status_changed_at, unseen, archived
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        uid,
                        m["account_id"],
                        m.get("adapter_id", "generic_web"),
                        m.get("journal", ""),
                        m.get("manuscript_id", ""),
                        m.get("title", ""),
                        m.get("raw_status", ""),
                        m.get("stage", Stage.UNKNOWN.value),
                        m.get("submitted_date", ""),
                        m.get("updated_date", ""),
                        m.get("due_date", ""),
                        m.get("detail_url", ""),
                        json.dumps(m.get("extra") or {}, ensure_ascii=False),
                        m.get("first_seen_at") or now,
                        m.get("last_seen_at") or now,
                        m.get("status_changed_at") or now,
                        1 if m.get("archived") else 0,
                    ),
                )
                for ev in data.get("histories", {}).get(uid, []):
                    conn.execute(
                        """
                        INSERT INTO status_history(manuscript_uid, old_status, new_status, new_stage, detected_at, note)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            uid,
                            ev.get("old_status", ""),
                            ev.get("new_status", ""),
                            ev.get("new_stage", Stage.UNKNOWN.value),
                            ev.get("detected_at") or now,
                            ev.get("note", "restored"),
                        ),
                    )
                ms_count += 1

        self.add_log("info", "备份恢复", f"已恢复 {acc_count} 个平台配置与 {ms_count} 篇稿件记录")
        return acc_count, ms_count

    def clear_all_data(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                DELETE FROM deadline_alerts;
                DELETE FROM status_history;
                DELETE FROM manuscripts;
                DELETE FROM accounts;
                DELETE FROM activity_logs;
                """
            )
