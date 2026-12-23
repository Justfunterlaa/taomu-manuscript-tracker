"""Tests for SMTP email notification builder, config persistence, and delivery."""

from datetime import datetime
import pathlib
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from taomu_tracker.core.crypto import SecretVault
from taomu_tracker.core.models import DeadlineAlert, ManuscriptRecord, Stage, StatusChange
from taomu_tracker.core.notifier import (
    EmailConfig,
    abbreviate_journal,
    build_change_email,
    load_email_config,
    render_deadline_alert_email_parts,
    send_email,
    send_smtp_email,
)
from taomu_tracker.core.storage import TrackerStore


class TestEmailNotifier(unittest.TestCase):
    def test_journal_abbreviation(self):
        self.assertEqual(
            abbreviate_journal("IEEE Transactions on Neural Networks and Learning Systems"),
            "IEEE TNNLS",
        )
        self.assertEqual(
            abbreviate_journal("IEEE Transactions on Industrial Informatics"),
            "IEEE TII",
        )
        self.assertEqual(
            abbreviate_journal("IEEE Transactions on Fuzzy Systems"),
            "IEEE TFS",
        )
        self.assertEqual(
            abbreviate_journal("IEEE Transactions on Some Brand New Area"),
            "IEEE TSBNA",
        )

    def test_build_change_email_content(self):
        rec = ManuscriptRecord(
            uid="ms_test1",
            account_id="acc_1",
            adapter_id="ieee_portal",
            journal="IEEE Transactions on Neural Networks and Learning Systems",
            manuscript_id="TNNLS-2026-P-53338",
            title="Multi-Robot Task Planning",
            raw_status="Under Review",
            stage=Stage.UNDER_REVIEW,
            submitted_date="2026-12-15",
            detail_url="https://ieee.submission.researchexchange.com/submission/dashboard",
        )
        msg = build_change_email(
            [StatusChange(manuscript=rec, old_status="With Editor", new_status="Under Review")],
            "sender@qq.com",
            "dest@qq.com",
        )
        self.assertEqual(msg["Subject"], "IEEE TNNLS：With Editor → Under Review")
        self.assertNotIn("桃牧投稿追踪", msg["Subject"])
        self.assertEqual(msg["To"], "dest@qq.com")
        plain = msg.get_body(preferencelist=("plain",)).get_content()
        html = msg.get_body(preferencelist=("html",)).get_content()
        self.assertIn("TNNLS-2026-P-53338", plain)
        self.assertIn("初次投稿时间", plain)
        self.assertIn("状态更新时间", plain)
        self.assertIn("打开投稿系统查看详情", html)
        self.assertIn("外审中 (Under Review)", html)

        # Verify revision due date appears prominently in both plain text and HTML cards
        rev_rec = ManuscriptRecord(
            uid="ms_rev1",
            account_id="acc_1",
            adapter_id="ieee_portal",
            journal="IEEE Transactions on Industrial Informatics",
            manuscript_id="TII-26-11292",
            title="Redundancy-Based Data-Driven Iterative Learning Control",
            raw_status="In Revision",
            stage=Stage.REVISION,
            submitted_date="2026-11-13",
            due_date="2027-01-05 12:59",
            detail_url="https://ieee.submission.researchexchange.com/submission/dashboard",
        )
        rev_msg = build_change_email(
            [StatusChange(manuscript=rev_rec, old_status="Under Review", new_status="In Revision")],
            "sender@qq.com",
            "dest@qq.com",
        )
        rev_plain = rev_msg.get_body(preferencelist=("plain",)).get_content()
        rev_html = rev_msg.get_body(preferencelist=("html",)).get_content()
        self.assertIn("回复截稿时间：2027-01-05 12:59", rev_plain)
        self.assertIn("回复截稿时间", rev_html)
        self.assertIn("2027-01-05 12:59", rev_html)

    def test_render_deadline_alert_email_parts(self):
        rec = ManuscriptRecord(
            uid="ms_due1",
            account_id="acc_1",
            adapter_id="ieee_portal",
            journal="IEEE Transactions on Industrial Informatics",
            manuscript_id="TII-26-11292",
            title="Redundancy-Based Data-Driven Iterative Learning Control",
            raw_status="In Revision",
            stage=Stage.REVISION,
            submitted_date="2026-11-13",
            due_date="2027-01-05 12:59",
            detail_url="https://ieee.submission.researchexchange.com/submission/dashboard",
        )
        alert7 = DeadlineAlert(
            manuscript=rec,
            days_left=7,
            due_display="2027-01-05 12:59（剩 7 天）",
            milestone="window_7d",
        )
        subj, plain, html = render_deadline_alert_email_parts(
            [alert7], now_dt=datetime(2026, 12, 29, 9, 0)
        )
        self.assertEqual(subj, "截稿预警（剩 7 天）IEEE TII：2027-01-05 12:59")
        self.assertIn("TII-26-11292", plain)
        self.assertIn("距离回复截稿剩余 7 天", html)
        self.assertIn("#B45309", html)

        alert2 = DeadlineAlert(
            manuscript=rec,
            days_left=2,
            due_display="2027-01-05 12:59（剩 2 天）",
            milestone="day_3",
        )
        subj2, _, html2 = render_deadline_alert_email_parts(
            [alert2], now_dt=datetime(2027, 1, 3, 9, 0)
        )
        self.assertEqual(subj2, "截稿预警（剩 2 天）IEEE TII：2027-01-05 12:59")
        self.assertIn("#991B1B", html2)

    def test_encrypted_email_password_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td)
            store = TrackerStore(p / "mail.db", SecretVault(p / "v.key"))
            store.save_settings(
                {
                    "email_notify_enabled": True,
                    "email_provider": "smtp",
                    "email_smtp_host": "smtp.qq.com",
                    "email_smtp_port": 465,
                    "email_use_ssl": True,
                    "email_sender": "me@qq.com",
                    "email_recipient": "me@qq.com",
                }
            )
            store.set_email_password("authcode-16chars")
            raw_enc = store.get_settings()["email_password_enc"]
            self.assertNotIn("authcode", raw_enc)
            cfg = load_email_config(store)
            self.assertTrue(cfg.is_ready())
            self.assertEqual(cfg.password, "authcode-16chars")

    @patch("taomu_tracker.core.notifier.smtplib.SMTP_SSL")
    def test_send_smtp_ssl(self, mock_ssl):
        server = MagicMock()
        mock_ssl.return_value.__enter__.return_value = server
        cfg = EmailConfig(
            enabled=True,
            provider="smtp",
            smtp_host="smtp.qq.com",
            smtp_port=465,
            use_ssl=True,
            sender="me@qq.com",
            password="secret",
            recipient="me@qq.com",
        )
        rec = ManuscriptRecord(
            uid="ms_test2",
            account_id="acc_1",
            adapter_id="ieee_portal",
            journal="IEEE TII",
            manuscript_id="TII-26-11292",
            title="Iterative Learning Control",
            raw_status="Accepted",
            stage=Stage.ACCEPTED,
        )
        msg = build_change_email([StatusChange(manuscript=rec, old_status="Under Review", new_status="Accepted")], cfg.sender, cfg.recipient)
        send_smtp_email(cfg, msg)
        server.login.assert_called_once_with("me@qq.com", "secret")
        server.send_message.assert_called_once()

    @patch("taomu_tracker.core.notifier.urllib.request.urlopen")
    def test_send_via_resend_api_and_key_persistence(self, mock_urlopen):
        import json

        mock_resp = MagicMock()
        mock_resp.read.return_value = b'{"id":"em_123"}'
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td)
            store = TrackerStore(p / "resend.db", SecretVault(p / "v.key"))
            store.save_settings({"email_notify_enabled": True, "email_provider": "resend", "email_recipient": "author@uni.edu"})
            store.set_resend_api_key("re_live_demo_key_999")
            cfg = load_email_config(store)
            self.assertEqual(cfg.provider, "resend")
            self.assertEqual(cfg.resend_api_key, "re_live_demo_key_999")
            self.assertTrue(cfg.is_ready())

            send_email(cfg, "Status Update", "Plain body", "<p>HTML body</p>")
            req = mock_urlopen.call_args[0][0]
            self.assertEqual(req.full_url, "https://api.resend.com/emails")
            self.assertEqual(req.headers["Authorization"], "Bearer re_live_demo_key_999")
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["to"], ["author@uni.edu"])
            self.assertIn("onboarding@resend.dev", body["from"])


if __name__ == "__main__":
    unittest.main()
