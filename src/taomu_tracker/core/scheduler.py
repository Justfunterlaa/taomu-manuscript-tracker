"""Background Qt worker threads and periodic scheduler for manuscript polling."""

from __future__ import annotations

import time
from typing import Callable

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal

from ..adapters import get_adapter
from .browser import BrowserSessionManager
from .models import CheckResult, PortalAccount, StatusChange
from .storage import TrackerStore


class _PollWorker(QThread):
    """Runs one or more portal checks sequentially off the GUI thread."""

    account_started = pyqtSignal(str)
    account_finished = pyqtSignal(object, list)  # (CheckResult, list[StatusChange])
    all_finished = pyqtSignal()

    def __init__(
        self,
        store: TrackerStore,
        browser: BrowserSessionManager,
        account_ids: list[str],
        headless: bool = True,
    ) -> None:
        super().__init__()
        self._store = store
        self._browser = browser
        self._account_ids = account_ids
        self._headless = headless
        self._stop_requested = False

    def request_stop(self) -> None:
        self._stop_requested = True

    def run(self) -> None:
        try:
            for aid in self._account_ids:
                if self._stop_requested:
                    break
                account = self._store.get_account(aid, include_secrets=True)
                if account is None or not account.enabled or account.adapter_id == "manual":
                    continue
                self.account_started.emit(aid)
                result = self._run_one(account)
                changes = self._store.apply_check_result(result)
                self.account_finished.emit(result, changes)
        finally:
            self.all_finished.emit()

    def _run_one(self, account: PortalAccount) -> CheckResult:
        t0 = time.monotonic()
        adapter = get_adapter(account.adapter_id)
        if adapter is None:
            return CheckResult(
                account_id=account.id,
                ok=False,
                message=f"未找到适配器：{account.adapter_id}",
            )
        try:
            res = adapter.check(account, self._browser, headless=self._headless)
            res.elapsed_ms = int((time.monotonic() - t0) * 1000)
            return res
        except Exception as exc:
            return CheckResult(
                account_id=account.id,
                ok=False,
                message=f"查询异常：{exc}",
                elapsed_ms=int((time.monotonic() - t0) * 1000),
            )


class _InteractiveLoginWorker(QThread):
    """Opens a visible Playwright browser window for user login without freezing Qt UI."""

    finished_url = pyqtSignal(str, str)  # (final_url, error_message)

    def __init__(self, browser: BrowserSessionManager, start_url: str) -> None:
        super().__init__()
        self._browser = browser
        self._start_url = start_url

    def run(self) -> None:
        try:
            final_url = self._browser.open_interactive_login(self._start_url)
            self.finished_url.emit(final_url, "")
        except Exception as exc:
            self.finished_url.emit("", str(exc))


class PollScheduler(QObject):
    """Coordinates manual refresh triggers, periodic background timers, and interactive login."""

    poll_state_changed = pyqtSignal(bool)
    account_checking = pyqtSignal(str)
    account_updated = pyqtSignal(object, list)
    status_changes_detected = pyqtSignal(list)

    def __init__(self, store: TrackerStore, browser: BrowserSessionManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._browser = browser
        self._worker: _PollWorker | None = None
        self._login_worker: _InteractiveLoginWorker | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check_all)
        self.apply_settings()

    @property
    def is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def apply_settings(self) -> None:
        cfg = self._store.get_settings()
        minutes = max(15, int(cfg.get("poll_interval_minutes", 180)))
        self._browser.set_preferred_channel(str(cfg.get("browser_channel", "auto")))
        self._timer.start(minutes * 60 * 1000)

    def check_all(self) -> bool:
        accounts = [a.id for a in self._store.list_accounts() if a.enabled and a.adapter_id != "manual"]
        if not accounts:
            return False
        return self.check_accounts(accounts)

    def check_account(self, account_id: str) -> bool:
        return self.check_accounts([account_id])

    def check_accounts(self, account_ids: list[str]) -> bool:
        if self.is_busy or not account_ids:
            return False
        cfg = self._store.get_settings()
        headless = bool(cfg.get("headless_poll", True))
        self._worker = _PollWorker(self._store, self._browser, account_ids, headless=headless)
        self._worker.account_started.connect(self.account_checking)
        self._worker.account_finished.connect(self._on_account_finished)
        self._worker.all_finished.connect(self._on_all_finished)
        self.poll_state_changed.emit(True)
        self._worker.start()
        return True

    def launch_interactive_login(
        self,
        start_url: str,
        on_done: Callable[[str, str], None],
    ) -> bool:
        if self._login_worker is not None and self._login_worker.isRunning():
            return False
        self._login_worker = _InteractiveLoginWorker(self._browser, start_url)
        self._login_worker.finished_url.connect(on_done)
        self._login_worker.start()
        return True

    def shutdown(self) -> None:
        self._timer.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()
            self._worker.wait(3000)
        if self._login_worker is not None and self._login_worker.isRunning():
            self._login_worker.wait(2000)

    def _on_account_finished(self, result: CheckResult, changes: list[StatusChange]) -> None:
        self.account_updated.emit(result, changes)
        if changes:
            self.status_changes_detected.emit(changes)

    def _on_all_finished(self) -> None:
        self.poll_state_changed.emit(False)
        self._worker = None
