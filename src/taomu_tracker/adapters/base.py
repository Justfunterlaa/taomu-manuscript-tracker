"""Base adapter contract, publisher grouping metadata, and preset descriptors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..core.browser import BrowserSessionManager
    from ..core.models import CheckResult, ParsedManuscript, PortalAccount


@dataclass(frozen=True)
class AdapterField:
    """Declarative input field rendered by the Add/Edit Portal dialog."""

    key: str  # "portal_url" | "username" | "password" | custom config key
    label: str
    placeholder: str = ""
    secret: bool = False
    multiline: bool = False
    required: bool = False


@dataclass(frozen=True)
class JournalPreset:
    """Verified journal or portal entry preset that auto-fills display name and URL."""

    label: str
    url: str
    display_name: str = ""


@dataclass(frozen=True)
class AdapterMeta:
    """Human-facing metadata describing an academic portal adapter."""

    id: str
    name: str
    publisher: str
    section: str  # "major" | "conference" | "other"
    badge_text: str
    badge_color: str
    summary: str
    default_url: str = ""
    supports_interactive_login: bool = True
    quick_connect: bool = False
    help_text: str = ""
    fields: tuple[AdapterField, ...] = field(default_factory=tuple)
    presets: tuple[JournalPreset, ...] = field(default_factory=tuple)


class BasePortalAdapter(ABC):
    """Abstract base class implemented by every portal adapter."""

    meta: AdapterMeta

    @abstractmethod
    def check(
        self,
        account: PortalAccount,
        browser: BrowserSessionManager,
        *,
        headless: bool = True,
    ) -> CheckResult:
        """Poll the portal and return normalized ParsedManuscript entries."""

    def parse_captured_snapshots(
        self,
        account: PortalAccount,
        snapshots: list[tuple[str, str]],
    ) -> list[ParsedManuscript]:
        """Optional passive extraction from pages the user visited during interactive login."""
        return []
