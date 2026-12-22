"""Smoke tests for MainWindow initialization, filtering, and manual entry."""

import os
import pathlib
import tempfile
import unittest

from PyQt6.QtWidgets import QApplication

from taomu_tracker.core.browser import BrowserSessionManager
from taomu_tracker.core.crypto import SecretVault
from taomu_tracker.core.scheduler import PollScheduler
from taomu_tracker.core.storage import TrackerStore
from taomu_tracker.ui.main_window import MainWindow


class TestMainWindowSmoke(unittest.TestCase):
    def test_main_window_renders_and_filters(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            tmp_path = pathlib.Path(td)
            store = TrackerStore(tmp_path / "ui.db", SecretVault(tmp_path / "vault.key"))
            browser = BrowserSessionManager(tmp_path / "profile")
            scheduler = PollScheduler(store, browser)

            store.add_manual_manuscript(
                journal="CVPR 2027",
                manuscript_id="CVPR-1024",
                title="Fast Hierarchical Planning",
                raw_status="Under Review",
                submitted_date="2026-11-15",
                due_date="2027-01-10",
            )
            store.add_manual_manuscript(
                journal="IEEE T-RO",
                manuscript_id="TRO-888",
                title="Reliable Grasp Synthesis",
                raw_status="Accepted",
                submitted_date="2026-06-01",
            )

            win = MainWindow(store, scheduler, is_smoke_test=True)
            self.assertEqual(win._stat_labels["active"].text(), "1")
            self.assertEqual(win._stat_labels["under_review"].text(), "1")
            self.assertEqual(win._stat_labels["accepted"].text(), "1")
            self.assertEqual(win._ms_table.rowCount(), 1)
            self.assertEqual(win._ms_table.columnCount(), 6)
            self.assertIn("2027-01-10", win._ms_table.item(0, 4).text())
            self.assertTrue(win._dash_refresh_btn.isEnabled())
            self.assertTrue(bool(win._sync_info_lbl.text()))

            win._set_filter("all")
            self.assertEqual(win._ms_table.rowCount(), 2)

            win._search_edit.setText("CVPR")
            self.assertEqual(win._ms_table.rowCount(), 1)

            win.quit_application()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
