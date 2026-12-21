"""Registry of all built-in Taomu Manuscript Tracker portal adapters."""

from __future__ import annotations

from .base import AdapterMeta, BasePortalAdapter
from .browser_portals import (
    EditorialManagerAdapter,
    GenericWebPortalAdapter,
    IEEEAuthorPortalAdapter,
    MDPIAdapter,
    PaperPlazaAdapter,
    ScholarOneAdapter,
    SpringerNatureAdapter,
    WileyAdapter,
)
from .public_apis import ArxivAdapter, ElsevierTrackAdapter, OpenReviewAdapter

_ADAPTER_INSTANCES: list[BasePortalAdapter] = [
    IEEEAuthorPortalAdapter(),
    ScholarOneAdapter(),
    ElsevierTrackAdapter(),
    SpringerNatureAdapter(),
    WileyAdapter(),
    MDPIAdapter(),
    PaperPlazaAdapter(),
    OpenReviewAdapter(),
    ArxivAdapter(),
    EditorialManagerAdapter(),
    GenericWebPortalAdapter(),
]

_ADAPTER_MAP: dict[str, BasePortalAdapter] = {a.meta.id: a for a in _ADAPTER_INSTANCES}


def list_adapters() -> list[BasePortalAdapter]:
    return list(_ADAPTER_INSTANCES)


def list_adapter_metas() -> list[AdapterMeta]:
    return [a.meta for a in _ADAPTER_INSTANCES]


def get_adapter(adapter_id: str) -> BasePortalAdapter | None:
    return _ADAPTER_MAP.get(adapter_id)
