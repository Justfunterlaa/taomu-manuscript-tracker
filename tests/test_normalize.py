"""Tests for manuscript status classification, date normalization, and UID stability."""

from datetime import datetime
import unittest

from taomu_tracker.core.models import Stage
from taomu_tracker.core.normalize import (
    build_manuscript_uid,
    classify_stage,
    format_due_countdown,
    normalize_date,
    normalize_due_date,
)


class TestNormalize(unittest.TestCase):
    def test_classify_stage_english_and_chinese(self):
        self.assertEqual(classify_stage("Submitted to Journal"), Stage.SUBMITTED)
        self.assertEqual(classify_stage("With Editor"), Stage.EDITORIAL)
        self.assertEqual(classify_stage("Awaiting Admin Processing"), Stage.EDITORIAL)
        self.assertEqual(classify_stage("Under Review"), Stage.UNDER_REVIEW)
        self.assertEqual(classify_stage("Reviewers Invited"), Stage.UNDER_REVIEW)
        self.assertEqual(classify_stage("Required Reviews Completed"), Stage.DECISION)
        self.assertEqual(classify_stage("Decision in Process"), Stage.DECISION)
        self.assertEqual(classify_stage("Major Revision"), Stage.REVISION)
        self.assertEqual(classify_stage("Reject and Resubmit"), Stage.REVISION)
        self.assertEqual(classify_stage("Accept as Regular Paper"), Stage.ACCEPTED)
        self.assertEqual(classify_stage("Rejected"), Stage.REJECTED)
        self.assertEqual(classify_stage("Withdrawn by Author"), Stage.WITHDRAWN)
        self.assertEqual(classify_stage("外审中"), Stage.UNDER_REVIEW)
        self.assertEqual(classify_stage("退修待返修"), Stage.REVISION)
        self.assertEqual(classify_stage("已录用"), Stage.ACCEPTED)

    def test_normalize_date_formats(self):
        self.assertEqual(normalize_date("2026-12-21T08:15:00Z"), "2026-12-21")
        self.assertEqual(normalize_date("21-Dec-2026"), "2026-12-21")
        self.assertEqual(normalize_date("Dec 21, 2026"), "2026-12-21")
        self.assertEqual(normalize_date("2026年12月21日"), "2026-12-21")
        self.assertEqual(normalize_date("15 December 2026 by Tao Shi"), "2026-12-15")
        self.assertEqual(normalize_date("13 November 2026 by Tao Shi"), "2026-11-13")
        self.assertEqual(normalize_date("2026/05/03 14:20"), "2026-05-03")
        self.assertEqual(normalize_date(""), "")

    def test_build_manuscript_uid_stability(self):
        u1 = build_manuscript_uid("acc_1", "TPAMI-2026-01-0099", "Any Title")
        u2 = build_manuscript_uid("acc_1", "tpami-2026-01-0099", "Slightly Edited Title")
        u3 = build_manuscript_uid("acc_2", "TPAMI-2026-01-0099", "Any Title")
        self.assertEqual(u1, u2)
        self.assertNotEqual(u1, u3)
        t1 = build_manuscript_uid("acc_1", "", "Deep Spatial Planning for Robotics!")
        t2 = build_manuscript_uid("acc_1", "", "deep spatial planning for robotics")
        self.assertEqual(t1, t2)

    def test_normalize_due_date_and_countdown(self):
        self.assertEqual(
            normalize_due_date("Due by 5 January 2027 at 12:59 GMT+8"),
            "2027-01-05 12:59",
        )
        self.assertEqual(normalize_due_date("Revision Due: 15-Jan-2027"), "2027-01-15")
        self.assertEqual(normalize_due_date("2027年1月5日"), "2027-01-05")
        txt, days = format_due_countdown("2027-01-05 12:59", now_dt=datetime(2026, 12, 22, 9, 0))
        self.assertEqual(days, 14)
        self.assertEqual(txt, "2027-01-05 12:59（剩 14 天）")
        txt0, d0 = format_due_countdown("2027-01-05", now_dt=datetime(2027, 1, 5, 10, 0))
        self.assertEqual((txt0, d0), ("2027-01-05（今日截止）", 0))


if __name__ == "__main__":
    unittest.main()
