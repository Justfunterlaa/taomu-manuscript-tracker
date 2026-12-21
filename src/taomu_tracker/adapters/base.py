"""Base adapter contract and metadata descriptors for academic submission portals."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..core.browser import BrowserSessionManager
    from ..core.models import CheckResult, PortalAccount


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
class AdapterMeta:
    """Human-facing metadata describing an academic portal adapter."""

    id: str
    name: str
    category: str
    summary: str
    default_url: str = ""
    supports_interactive_login: bool = True
    help_text: str = ""
    fields: tuple[AdapterField, ...] = field(default_factory=tuple)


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
