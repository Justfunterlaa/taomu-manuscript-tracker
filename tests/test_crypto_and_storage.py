"""Tests for SecretVault, SQLite diffing, Markdown export, backup, and cross-platform paths."""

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


if __name__ == "__main__":
    unittest.main()
