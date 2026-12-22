"""Tests for clean-room HTML table extraction, Elsevier, OpenReview, and arXiv parsers."""

import unittest

from taomu_tracker.adapters.browser_portals import extract_rex_manuscripts
from taomu_tracker.adapters.public_apis import (
    extract_elsevier_uuids,
    parse_arxiv_atom,
    parse_elsevier_payload,
    parse_openreview_notes,
)
from taomu_tracker.adapters.table_extractor import (
    extract_manuscripts_from_html,
    looks_like_challenge_page,
    looks_like_login_page,
)


class TestAdapters(unittest.TestCase):
    def test_html_table_extractor_scholarone_like(self):
        html = """
        <html>
          <head><title>IEEE Transactions on Robotics - ScholarOne Manuscripts</title></head>
          <body>
            <table>
              <tr>
                <th>Manuscript ID</th>
                <th>Manuscript Title</th>
                <th>Status</th>
                <th>Date Submitted</th>
              </tr>
              <tr>
                <td>TRO-2026-0412</td>
                <td><a href="/paper/412">Hierarchical Planning for Dexterous Manipulation</a></td>
                <td>Under Review</td>
                <td>12-Nov-2026</td>
              </tr>
              <tr>
                <td>TRO-2026-0188</td>
                <td><a href="/paper/188">Fast Collision Avoidance in Cluttered Scenes</a></td>
                <td>Major Revision</td>
                <td>03-Aug-2026</td>
              </tr>
            </table>
          </body>
        </html>
        """
        items = extract_manuscripts_from_html(
            html,
            base_url="https://mc.manuscriptcentral.com/tro",
        )
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].journal, "IEEE Transactions on Robotics")
        self.assertEqual(items[0].manuscript_id, "TRO-2026-0412")
        self.assertEqual(items[0].raw_status, "Under Review")
        self.assertEqual(items[0].submitted_date, "2026-11-12")
        self.assertEqual(items[0].detail_url, "https://mc.manuscriptcentral.com/paper/412")
        self.assertEqual(items[1].raw_status, "Major Revision")

    def test_html_table_extractor_chinese_portal(self):
        html = """
        <html>
          <head><title>自动化学报作者中心</title></head>
          <body>
            <table>
              <tr><th>稿件编号</th><th>稿件标题</th><th>当前状态</th><th>投稿日期</th></tr>
              <tr><td>AAS-2026-091</td><td>基于层级采样的具身规划方法</td><td>外审中</td><td>2026年11月08日</td></tr>
            </table>
          </body>
        </html>
        """
        items = extract_manuscripts_from_html(html, default_journal="自动化学报")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].journal, "自动化学报")
        self.assertEqual(items[0].manuscript_id, "AAS-2026-091")
        self.assertEqual(items[0].submitted_date, "2026-11-08")

    def test_login_and_challenge_page_detection(self):
        self.assertTrue(
            looks_like_login_page('<form><input type="password" name="pw"></form>', "https://example.org/")
        )
        self.assertTrue(
            looks_like_login_page(
                "<html></html>",
                "https://www.ieee.org/profile/public/createwebaccount/showCreateAccount.html?autoSignin=Y",
            )
        )
        self.assertTrue(
            looks_like_login_page(
                "<html></html>",
                "https://idp-personal-authenticator.springernature.com/gateway",
            )
        )
        self.assertTrue(
            looks_like_challenge_page("<html><title>Just a moment...</title></html>", "https://mc.manuscriptcentral.com/tpami-cs", "Just a moment...")
        )
        self.assertTrue(
            looks_like_challenge_page("<html><title>Access Denied</title></html>", "https://susy.mdpi.com/user/manuscripts/status", "Access Denied")
        )
        self.assertFalse(
            looks_like_login_page("<table><tr><td>Under Review</td></tr></table>", "https://example.org/author")
        )
        self.assertFalse(
            looks_like_challenge_page("<table><tr><td>Under Review</td></tr></table>", "https://example.org/author", "Author Center")
        )

    def test_elsevier_uuid_and_payload(self):
        raw = """
        https://track.authorhub.elsevier.com/?uuid=11111111-2222-3333-4444-555555555555
        11111111-2222-3333-4444-555555555555
        """
        uuids = extract_elsevier_uuids(raw)
        self.assertEqual(uuids, ["11111111-2222-3333-4444-555555555555"])

        ms = parse_elsevier_payload(
            uuids[0],
            {
                "JournalName": "Pattern Recognition",
                "ManuscriptTitle": "Robust Point Cloud Registration",
                "PubdNumber": "PR-D-26-01928",
                "Status": 3,
                "SubmissionDate": "2026-10-15T00:00:00Z",
                "ReviewEvents": [
                    {"Event": "REVIEWER_INVITED"},
                    {"Event": "REVIEWER_INVITED"},
                    {"Event": "REVIEWER_ACCEPTED"},
                    {"Event": "REVIEWER_COMPLETED"},
                ],
            },
        )
        self.assertEqual(ms.journal, "Pattern Recognition")
        self.assertEqual(ms.manuscript_id, "PR-D-26-01928")
        self.assertIn("Under Review", ms.raw_status)
        self.assertIn("邀请 2 / 接受 1 / 完成 1", ms.raw_status)

    def test_openreview_notes_parser(self):
        notes = [
            {
                "id": "abc1234567",
                "forum": "abc1234567",
                "number": 4210,
                "cdate": 1767225600000,
                "content": {
                    "title": {"value": "Efficient Diffusion Policies"},
                    "venue": {"value": "ICLR 2026 Oral"},
                    "venueid": {"value": "ICLR.cc/2026/Conference"},
                },
            }
        ]
        parsed = parse_openreview_notes(notes)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].manuscript_id, "#4210")
        self.assertEqual(parsed[0].journal, "ICLR.cc")
        self.assertEqual(parsed[0].raw_status, "ICLR 2026 Oral")

    def test_arxiv_atom_parser(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry>
            <id>http://arxiv.org/abs/2612.01234v2</id>
            <updated>2026-12-18T12:00:00Z</updated>
            <published>2026-12-01T10:00:00Z</published>
            <title>Test Paper on Embodied Planning</title>
            <arxiv:comment>Accepted at CVPR 2027</arxiv:comment>
          </entry>
        </feed>
        """
        parsed = parse_arxiv_atom(xml)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].manuscript_id, "2612.01234v2")
        self.assertIn("Accepted at CVPR 2027", parsed[0].raw_status)

    def test_ieee_rex_dashboard_parser(self):
        html = """
        <html>
          <head><title>My Submissions | IEEE Publishing</title></head>
          <body>
            <div class="filters">
              <div>Publication</div><div>All Publications</div>
              <div>Submission Status</div><div>All Submission Statuses</div>
              <div>Author Role</div><div>All Roles</div>
            </div>
            <div class="card">
              <div>IEEE Transactions on Neural Networks and Learning Systems</div>
              <div>Regular Paper</div>
              <h3>Multi-Robot Task Planning via Error-Informed Process Reward Learning</h3>
              <dl>
                <dt>Submission Status</dt><dd>Under Review</dd>
                <dt>Manuscript ID</dt><dd>TNNLS-2026-P-53338</dd>
                <dt>Submitted On</dt><dd>15 December 2026 by Author A</dd>
                <dt>Submission Started</dt><dd>15 December 2026 by Author A</dd>
              </dl>
              <a href="/submission/overview/1">Submission overview</a>
            </div>
            <div class="card">
              <div>IEEE Transactions on Industrial Informatics</div>
              <div>Regular Paper</div>
              <h3>Redundancy-Based Data-Driven Iterative Learning Control</h3>
              <dl>
                <dt>Submission Status</dt><dd>Under Review</dd>
                <dt>Manuscript ID</dt><dd>TII-26-11292</dd>
                <dt>Submitted On</dt><dd>13 November 2026 by Author A</dd>
              </dl>
              <a href="/submission/overview/2">Submission overview</a>
            </div>
          </body>
        </html>
        """
        items = extract_rex_manuscripts(
            html,
            default_journal="IEEE Author Portal",
            base_url="https://ieee.submission.researchexchange.com/submission/dashboard",
        )
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].journal, "IEEE Transactions on Neural Networks and Learning Systems")
        self.assertEqual(items[0].manuscript_id, "TNNLS-2026-P-53338")
        self.assertEqual(items[0].raw_status, "Under Review")
        self.assertEqual(items[0].submitted_date, "2026-12-15")
        self.assertEqual(items[0].detail_url, "https://ieee.submission.researchexchange.com/submission/overview/1")
        self.assertEqual(items[1].journal, "IEEE Transactions on Industrial Informatics")
        self.assertEqual(items[1].manuscript_id, "TII-26-11292")
        self.assertEqual(items[1].submitted_date, "2026-11-13")

    def test_ieee_rex_in_revision_extracts_due_date(self):
        html = """
        <div>All Submission Statuses</div>
        <div>Author Role</div>
        <div>Submitting Author Only</div>
        <div>IEEE Transactions on Industrial Informatics</div>
        <div>Regular Paper</div>
        <h3>Redundancy-Based Data-Driven Iterative Learning Control</h3>
        <div>Submission Status</div><div>In Revision</div><div>(Revision 1)</div>
        <div>Manuscript ID</div><div>TII-26-11292</div>
        <div>Submitted On</div><div>13 November 2026 by Tao Shi</div>
        <div>Due by 5 January 2027 at 12:59 GMT+8</div>
        <a href="/submission/revise/11292">Revise Submission</a>
        """
        items = extract_rex_manuscripts(
            html,
            default_journal="IEEE Author Portal",
            base_url="https://ieee.submission.researchexchange.com/submission/dashboard",
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].manuscript_id, "TII-26-11292")
        self.assertEqual(items[0].raw_status, "In Revision")
        self.assertEqual(items[0].due_date, "2027-01-05 12:59")
        self.assertEqual(
            items[0].detail_url,
            "https://ieee.submission.researchexchange.com/submission/revise/11292",
        )


if __name__ == "__main__":
    unittest.main()
