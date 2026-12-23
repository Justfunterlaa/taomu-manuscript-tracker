"""Tests for SecretVault, SQLite diffing, Markdown export, backup, and cross-platform paths."""

from datetime import datetime
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

from taomu_tracker.core import browser as browser_mod
from taomu_tracker.core import paths as paths_mod
from taomu_tracker.core.crypto import SecretVault, open_backup, seal_backup
from taomu_tracker.core.models import CheckResult, ParsedManuscript, Stage
from taomu_tracker.core.storage import TrackerStore


class TestCryptoAndStorage(unittest.TestCase):
    def test_secret_vault_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            key_file = pathlib.Path(td) / "vault.key"
            vault1 = SecretVault(key_file)
            token = vault1.encrypt_str("S3cr3t-Pass!#2026")
            self.assertNotIn("S3cr3t", token)
            self.assertTrue(key_file.exists())

            vault2 = SecretVault(key_file)
            self.assertEqual(vault2.decrypt_str(token), "S3cr3t-Pass!#2026")

    def test_backup_seal_and_open_wrong_password(self):
        blob = seal_backup({"hello": "taomu", "count": 3}, "strong-pass")
        self.assertEqual(open_backup(blob, "strong-pass"), {"hello": "taomu", "count": 3})
        with self.assertRaises(Exception):
            open_backup(blob, "wrong-pass")
        with self.assertRaises(ValueError):
            seal_backup({}, "123")

    def test_storage_diffing_timeline_export_and_backup(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = pathlib.Path(td)
            vault = SecretVault(tmp_path / "vault.key")
            store = TrackerStore(tmp_path / "tracker.db", vault)

            acct = store.upsert_account(
                adapter_id="scholarone",
                display_name="IEEE TPAMI",
                portal_url="https://mc.manuscriptcentral.com/tpami-cs",
                username="author@uni.edu",
                password="my-secret-password",
            )
            loaded_secret = store.get_account(acct.id, include_secrets=True)
            self.assertIsNotNone(loaded_secret)
            self.assertEqual(loaded_secret.password, "my-secret-password")

            c1 = store.apply_check_result(
                CheckResult(
                    account_id=acct.id,
                    ok=True,
                    manuscripts=[
                        ParsedManuscript(
                            journal="IEEE TPAMI",
                            manuscript_id="TPAMI-2026-12-001",
                            title="Unified Perception and Control",
                            raw_status="With Editor",
                            submitted_date="2026-12-01",
                        )
                    ],
                )
            )
            self.assertEqual(c1, [])
            records = store.list_manuscripts()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].stage, Stage.EDITORIAL)
            self.assertFalse(records[0].unseen)

            c2 = store.apply_check_result(
                CheckResult(
                    account_id=acct.id,
                    ok=True,
                    manuscripts=[
                        ParsedManuscript(
                            journal="IEEE TPAMI",
                            manuscript_id="TPAMI-2026-12-001",
                            title="Unified Perception and Control",
                            raw_status="Under Review",
                            submitted_date="2026-12-01",
                        )
                    ],
                )
            )
            self.assertEqual(len(c2), 1)
            self.assertEqual(c2[0].old_status, "With Editor")
            self.assertEqual(c2[0].new_status, "Under Review")

            updated = store.list_manuscripts()[0]
            self.assertEqual(updated.stage, Stage.UNDER_REVIEW)
            self.assertTrue(updated.unseen)
            hist = store.get_history(updated.uid)
            self.assertEqual(len(hist), 2)
            self.assertEqual(hist[0].new_status, "With Editor")
            self.assertEqual(hist[1].new_status, "Under Review")

            md = store.export_markdown()
            self.assertIn("IEEE TPAMI", md)
            self.assertIn("With Editor -> Under Review", md)

            backup_blob = store.export_encrypted_backup("taomu2026")
            store2 = TrackerStore(tmp_path / "restored.db", SecretVault(tmp_path / "vault2.key"))
            acc_n, ms_n = store2.import_encrypted_backup(backup_blob, "taomu2026")
            self.assertEqual((acc_n, ms_n), (1, 1))
            restored_acct = store2.get_account(acct.id, include_secrets=True)
            self.assertIsNotNone(restored_acct)
            self.assertEqual(restored_acct.password, "my-secret-password")
            self.assertEqual(len(store2.get_history(updated.uid)), 2)

    def test_cross_platform_paths_and_macos_assets(self):
        with tempfile.TemporaryDirectory() as td:
            fake_home = pathlib.Path(td)
            with mock.patch.dict(os.environ, {"TAOMU_DATA_DIR": ""}, clear=False):
                with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(
                    pathlib.Path, "home", return_value=fake_home
                ):
                    mac_data = paths_mod.data_dir()
                    self.assertEqual(
                        mac_data,
                        fake_home / "Library" / "Application Support" / "TaomuManuscriptTracker",
                    )
                    self.assertTrue(mac_data.is_dir())
                    self.assertEqual(browser_mod._channel_candidates("auto")[0], "chrome")

                with mock.patch.object(sys, "platform", "win32"):
                    self.assertEqual(browser_mod._channel_candidates("auto")[0], "msedge")

        icns_file = paths_mod.asset_path("taomu.icns")
        self.assertTrue(icns_file.exists(), "macOS .icns icon must be present in assets/")
        self.assertEqual(icns_file.read_bytes()[:4], b"icns")

    def test_encrypted_browser_session_cookie_and_storage_persistence(self):
        class _FakePage:
            def __init__(self, url: str, storage: dict[str, str]):
                self.url = url
                self._storage = storage

            def evaluate(self, _js: str):
                return dict(self._storage)

        class _FakeContext:
            def __init__(self, initial_cookies: list[dict], pages: list[_FakePage]):
                self._cookies = list(initial_cookies)
                self.pages = list(pages)
                self.added_cookies: list[dict] = []
                self.init_scripts: list[str] = []

            def cookies(self):
                return list(self._cookies)

            def add_cookies(self, items: list[dict]):
                self.added_cookies.extend(items)
                self._cookies.extend(items)

            def add_init_script(self, script: str):
                self.init_scripts.append(script)

        # Verify cookie sanitization (session cookies preserved, expired persistent dropped, SameSite=None secured)
        s_cookie = browser_mod.sanitize_cookie_for_add(
            {
                "name": "KEYCLOAK_IDENTITY",
                "value": "jwt-secret-token",
                "domain": "auth.submission.researchexchange.com",
                "path": "/realms/ieee/",
                "expires": -1,
                "httpOnly": True,
                "secure": True,
                "sameSite": "Lax",
            }
        )
        self.assertIsNotNone(s_cookie)
        self.assertNotIn("expires", s_cookie)
        self.assertIsNone(
            browser_mod.sanitize_cookie_for_add(
                {"name": "OLD", "value": "x", "domain": ".ieee.org", "expires": 100.0},
                now=9999999999.0,
            )
        )
        none_ss = browser_mod.sanitize_cookie_for_add(
            {"name": "CROSS", "value": "v", "domain": ".ieee.org", "expires": -1, "sameSite": "None", "secure": False}
        )
        self.assertTrue(none_ss["secure"])

        with tempfile.TemporaryDirectory() as td:
            tmp_path = pathlib.Path(td)
            vault = SecretVault(tmp_path / "vault.key")
            mgr = browser_mod.BrowserSessionManager(tmp_path / "profile", preferred_channel="chrome", vault=vault)

            ctx1 = _FakeContext(
                initial_cookies=[
                    {
                        "name": "KEYCLOAK_IDENTITY",
                        "value": "super-secret-jwt-999",
                        "domain": "auth.submission.researchexchange.com",
                        "path": "/realms/ieee/",
                        "expires": -1,
                        "httpOnly": True,
                        "secure": True,
                        "sameSite": "Lax",
                    }
                ],
                pages=[
                    _FakePage(
                        "https://ieee.submission.researchexchange.com/submission/dashboard",
                        {"oidc.user:ieee": '{"access_token":"tok123"}'},
                    )
                ],
            )
            saved_n = mgr.save_context_session(ctx1, channel="chrome")
            self.assertEqual(saved_n, 1)

            enc_file = tmp_path / "profile" / "session_vault_chrome.enc"
            self.assertTrue(enc_file.exists())
            self.assertNotIn("super-secret-jwt-999", enc_file.read_text(encoding="utf-8"))

            # Simulate browser restart where Chromium wiped all Session Cookies and sessionStorage
            mgr2 = browser_mod.BrowserSessionManager(tmp_path / "profile", preferred_channel="chrome", vault=vault)
            ctx2 = _FakeContext(initial_cookies=[], pages=[])
            restored_n = mgr2.restore_context_session(ctx2, channel="chrome")
            self.assertEqual(restored_n, 1)
            self.assertEqual(ctx2.added_cookies[0]["name"], "KEYCLOAK_IDENTITY")
            self.assertEqual(ctx2.added_cookies[0]["value"], "super-secret-jwt-999")
            self.assertEqual(len(ctx2.init_scripts), 1)
            self.assertIn("https://ieee.submission.researchexchange.com", ctx2.init_scripts[0])

    def test_storage_ignores_status_label_prefix_and_boilerplate_corruption(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = pathlib.Path(td)
            store = TrackerStore(tmp_path / "guard.db", SecretVault(tmp_path / "vault.key"))
            acct = store.upsert_account(
                adapter_id="ieee_portal",
                display_name="IEEE Author Portal",
                portal_url="https://ieee.submission.researchexchange.com/submission/dashboard",
            )
            store.apply_check_result(
                CheckResult(
                    account_id=acct.id,
                    ok=True,
                    manuscripts=[
                        ParsedManuscript(
                            journal="IEEE Transactions on Neural Networks and Learning Systems",
                            manuscript_id="TNNLS-2026-P-53338",
                            title="Multi-Robot Task Planning via Error-Informed Process Reward Learning",
                            raw_status="Under Review",
                            submitted_date="2026-12-15",
                        )
                    ],
                )
            )
            # Simulate a noisy fallback scrape with "Submission Status " prefix, generic journal name,
            # boilerplate help copy as title, and a fake "Submission overview" entry.
            noisy_changes = store.apply_check_result(
                CheckResult(
                    account_id=acct.id,
                    ok=True,
                    manuscripts=[
                        ParsedManuscript(
                            journal="IEEE Author Portal",
                            manuscript_id="TNNLS-2026-P-53338",
                            title="This submission is under consideration and cannot be edited. Further information will be emailed to you by the journal editorial office.",
                            raw_status="Submission Status Under Review",
                            submitted_date="2026-12-15",
                        ),
                        ParsedManuscript(
                            journal="IEEE Author Portal",
                            manuscript_id="",
                            title="Submission overview",
                            raw_status="Learn about what to do if your manuscript was rejected.",
                        ),
                    ],
                )
            )
            self.assertEqual(noisy_changes, [])
            recs = store.list_manuscripts()
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0].journal, "IEEE Transactions on Neural Networks and Learning Systems")
            self.assertEqual(recs[0].title, "Multi-Robot Task Planning via Error-Informed Process Reward Learning")
            self.assertEqual(recs[0].raw_status, "Under Review")
            self.assertEqual(len(store.get_history(recs[0].uid)), 1)

    def test_deadline_alert_7day_milestones_and_deduplication(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = pathlib.Path(td)
            store = TrackerStore(tmp_path / "due.db", SecretVault(tmp_path / "vault.key"))
            rec = store.add_manual_manuscript(
                journal="IEEE Transactions on Industrial Informatics",
                manuscript_id="TII-26-11292",
                title="Redundancy-Based Data-Driven Iterative Learning Control",
                raw_status="In Revision",
                submitted_date="2026-11-13",
                due_date="2027-01-05 12:59",
            )
            # 13 days left -> outside 7-day warning window
            self.assertEqual(store.collect_pending_deadline_alerts(now_dt=datetime(2026, 12, 23, 16, 30)), [])

            # 7 days left -> triggers once for window_7d
            a7 = store.collect_pending_deadline_alerts(now_dt=datetime(2026, 12, 29, 9, 0))
            self.assertEqual(len(a7), 1)
            self.assertEqual((a7[0].days_left, a7[0].milestone), (7, "window_7d"))

            # Re-checking 1 hour later or at 5 days left -> deduplicated (no spam)
            self.assertEqual(store.collect_pending_deadline_alerts(now_dt=datetime(2026, 12, 29, 10, 0)), [])
            self.assertEqual(store.collect_pending_deadline_alerts(now_dt=datetime(2026, 12, 31, 9, 0)), [])

            # 3 days, 1 day, and due day checkpoints each fire once
            a3 = store.collect_pending_deadline_alerts(now_dt=datetime(2027, 1, 2, 9, 0))
            self.assertEqual([(a.days_left, a.milestone) for a in a3], [(3, "day_3")])
            self.assertEqual(store.collect_pending_deadline_alerts(now_dt=datetime(2027, 1, 3, 9, 0)), [])

            a1 = store.collect_pending_deadline_alerts(now_dt=datetime(2027, 1, 4, 9, 0))
            self.assertEqual([(a.days_left, a.milestone) for a in a1], [(1, "day_1")])

            a0 = store.collect_pending_deadline_alerts(now_dt=datetime(2027, 1, 5, 9, 0))
            self.assertEqual([(a.days_left, a.milestone) for a in a0], [(0, "day_0")])

            # Extension to a new due date automatically re-arms the 7-day alert
            store.update_manuscript_due_date(rec.uid, "2027-01-20 12:59")
            self.assertEqual(store.collect_pending_deadline_alerts(now_dt=datetime(2027, 1, 10, 9, 0)), [])
            a_ext = store.collect_pending_deadline_alerts(now_dt=datetime(2027, 1, 13, 9, 0))
            self.assertEqual([(a.days_left, a.milestone) for a in a_ext], [(7, "window_7d")])


if __name__ == "__main__":
    unittest.main()
