"""Domain models for Taomu Manuscript Tracker."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Stage(str, Enum):
    """Normalized lifecycle stage of an academic manuscript."""

    SUBMITTED = "submitted"
    EDITORIAL = "editorial"
    UNDER_REVIEW = "under_review"
    DECISION = "decision"
    REVISION = "revision"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    UNKNOWN = "unknown"

    @property
    def label_zh(self) -> str:
        return {
            Stage.SUBMITTED: "已投稿",
            Stage.EDITORIAL: "编辑处理",
            Stage.UNDER_REVIEW: "外审中",
            Stage.DECISION: "待决定",
            Stage.REVISION: "需修改",
            Stage.ACCEPTED: "已接收",
            Stage.REJECTED: "已拒稿",
            Stage.WITHDRAWN: "已撤稿",
            Stage.UNKNOWN: "其他状态",
        }[self]

    @property
    def label_en(self) -> str:
        return {
            Stage.SUBMITTED: "Submitted",
            Stage.EDITORIAL: "With Editor",
            Stage.UNDER_REVIEW: "Under Review",
            Stage.DECISION: "Decision",
            Stage.REVISION: "Revision",
            Stage.ACCEPTED: "Accepted",
            Stage.REJECTED: "Rejected",
            Stage.WITHDRAWN: "Withdrawn",
            Stage.UNKNOWN: "Other",
        }[self]

    @property
    def label_bilingual(self) -> str:
        return f"{self.label_zh} ({self.label_en})"

    @property
    def is_active(self) -> bool:
        return self not in {Stage.ACCEPTED, Stage.REJECTED, Stage.WITHDRAWN}

    @property
    def color_hex(self) -> str:
        return {
            Stage.SUBMITTED: "#5B6B7C",
            Stage.EDITORIAL: "#3B6EA5",
            Stage.UNDER_REVIEW: "#2D7A6E",
            Stage.DECISION: "#9A6324",
            Stage.REVISION: "#C85A3A",
            Stage.ACCEPTED: "#1F7A4C",
            Stage.REJECTED: "#9E3B3B",
            Stage.WITHDRAWN: "#7A7A7A",
            Stage.UNKNOWN: "#6E6A65",
        }[self]


@dataclass
class PortalAccount:
    """Configured academic submission portal connection."""

    id: str
    adapter_id: str
    display_name: str
    portal_url: str = ""
    username: str = ""
    password: str = ""
    config: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    last_checked_at: str = ""
    last_ok_at: str = ""
    last_status: str = "idle"
    last_error: str = ""
    created_at: str = ""


@dataclass
class ParsedManuscript:
    """Raw manuscript entry extracted by a portal adapter."""

    journal: str
    manuscript_id: str
    title: str
    raw_status: str
    submitted_date: str = ""
    updated_date: str = ""
    due_date: str = ""
    detail_url: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ManuscriptRecord:
    """Persisted manuscript state tracked across checks."""

    uid: str
    account_id: str
    adapter_id: str
    journal: str
    manuscript_id: str
    title: str
    raw_status: str
    stage: Stage
    submitted_date: str = ""
    updated_date: str = ""
    due_date: str = ""
    detail_url: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
    first_seen_at: str = ""
    last_seen_at: str = ""
    status_changed_at: str = ""
    unseen: bool = False
    archived: bool = False


@dataclass
class StatusEvent:
    """Single timeline entry recording a manuscript status transition."""

    id: int
    manuscript_uid: str
    old_status: str
    new_status: str
    new_stage: Stage
    detected_at: str
    note: str = ""


@dataclass
class StatusChange:
    """Detected change returned after synchronizing an account."""

    manuscript: ManuscriptRecord
    old_status: str
    new_status: str
    is_new: bool = False


@dataclass
class DeadlineAlert:
    """Pending revision deadline warning ready for desktop & email notification."""

    manuscript: ManuscriptRecord
    days_left: int
    due_display: str
    milestone: str


@dataclass
class CheckResult:
    """Outcome of polling one configured portal account."""

    account_id: str
    ok: bool
    manuscripts: list[ParsedManuscript] = field(default_factory=list)
    needs_login: bool = False
    message: str = ""
    elapsed_ms: int = 0
