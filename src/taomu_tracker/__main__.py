"""Application entrypoint with Windows single-instance activation and graceful shutdown."""

from __future__ import annotations

import argparse
import ctypes
import sys

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from . import APP_NAME_EN, APP_NAME_ZH, APP_VERSION
from .core.browser import BrowserSessionManager
from .core.crypto import SecretVault
from .core.paths import browser_profile_dir, db_path, vault_key_path
from .core.scheduler import PollScheduler
from .core.storage import TrackerStore
from .ui.main_window import MainWindow

_SINGLE_INSTANCE_KEY = "TaomuManuscriptTrackerSingleInstanceV1"


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Taomu.ManuscriptTracker.Desktop.1")
    except Exception:
        pass


def _notify_existing_instance() -> bool:
    """If another instance is already listening, ask it to show its window and return True."""
    sock = QLocalSocket()
    sock.connectToServer(_SINGLE_INSTANCE_KEY)
    if sock.waitForConnected(250):
        sock.write(b"SHOW\n")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def _start_instance_server(on_show) -> QLocalServer:
    QLocalServer.removeServer(_SINGLE_INSTANCE_KEY)
    server = QLocalServer()
    server.listen(_SINGLE_INSTANCE_KEY)

    def _on_conn() -> None:
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            if conn is not None:
                conn.waitForReadyRead(100)
                conn.readAll()
                conn.close()
                conn.deleteLater()
                on_show()

    server.newConnection.connect(_on_conn)
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="taomu-tracker", description=f"{APP_NAME_ZH} ({APP_NAME_EN})")
    parser.add_argument("--version", action="store_true", help="Print version and exit")
    parser.add_argument("--minimized", action="store_true", help="Start minimized to Windows system tray")
    parser.add_argument("--smoke-test", action="store_true", help="Initialize window briefly and exit cleanly")
    args = parser.parse_args(argv)

    if args.version:
        print(f"{APP_NAME_EN} {APP_VERSION}")
        return 0

    _set_windows_app_id()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME_ZH)
    app.setApplicationVersion(APP_VERSION)
    app.setQuitOnLastWindowClosed(False)
    if sys.platform == "win32":
        app.setFont(QFont("Microsoft YaHei UI", 10))

    if not args.smoke_test and _notify_existing_instance():
        return 0

    vault = SecretVault(vault_key_path())
    store = TrackerStore(db_path(), vault)
    settings = store.get_settings()
    browser = BrowserSessionManager(
        browser_profile_dir(),
        str(settings.get("browser_channel", "auto")),
        vault=vault,
    )
    scheduler = PollScheduler(store, browser)

    win = MainWindow(store, scheduler, is_smoke_test=args.smoke_test)
    server = None if args.smoke_test else _start_instance_server(win._restore_from_tray)
    if sys.platform == "darwin":
        # Clicking the macOS Dock icon restores the window when hidden in the menu bar.
        app.applicationStateChanged.connect(
            lambda st: win._restore_from_tray() if st == Qt.ApplicationState.ApplicationActive and not win.isVisible() else None
        )
    if not args.minimized:
        win.show()

    if args.smoke_test:
        QTimer.singleShot(800, win.quit_application)

    try:
        return app.exec()
    finally:
        if server is not None:
            server.close()


if __name__ == "__main__":
    raise SystemExit(main())
