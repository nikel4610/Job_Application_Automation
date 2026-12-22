import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from src import analyze_posting
from src.collection import site_search as search

CONFIG = dict(
    region=111000,
    job_codes=[10, 20],
    job_type=1,
    max_years=1,
    wanted_url="https://www.wanted.co.kr/wdlist/1",
)


def listing(count=1):
    items = "".join(
        f'<div class="list_item" id="rec-{n}"><div class="job_tit">'
        f'<a href="/zf_user/jobs/view?rec_idx={n}">가상 직무</a></div>'
        '<p class="career">신입 · 정규직</p></div>'
        for n in range(1, count + 1)
    )
    return (
        '<select id="sort"><option value="RD" selected>최신순</option></select>'
        '<a href="/zf_user/jobs/view?rec_idx=900">광고</a>'
        f'<section class="list_recruiting"><div class="list_body">{items}</div></section>'
    )


class SearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"SARAMIN_ACCESS_KEY": ""}))
        self.enterContext(patch.object(search.time, "sleep"))

    @patch.object(search, "api_rows")
    @patch.object(search, "read_page", return_value=listing(35))
    def test_site_default_sort_limit_and_holdout(self, read, api):
        (self.data / "evaluation_split.json").write_text('{"holdout":[{"id":"2"}]}')
        report = search.discover(CONFIG, ["saramin"], 0, self.data)
        api.assert_not_called()
        self.assertEqual([r["count"] for r in report["searches"]], [30, 30])
        self.assertEqual(len(report["items"]), 29)
        self.assertEqual(len(report["items"][0]["ranks"]), 2)
        self.assertNotIn("900", [i["id"] for i in report["items"]])
        query = parse_qs(urlsplit(read.call_args.args[0]).query)
        self.assertEqual(query["sort"], ["RD"])
        self.assertEqual(query["exp_max"], ["1"])

    @patch.object(search, "read_page")
    @patch.object(search.http.client, "HTTPSConnection")
    def test_key_uses_official_api_without_saving_key(self, conn, read):
        os.environ["SARAMIN_ACCESS_KEY"] = "private-fixture"
        job = dict(
            url="https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx=123",
            id="123",
            active=1,
            company={"detail": {"name": "sample"}},
            position={
                "title": "QA",
                "location": {"code": "111020", "name": "A"},
                "experience-level": {"code": 2, "min": 1, "name": "1 year"},
                "job-type": {"code": "1"},
            },
        )

        def reply():
            resp = io.BytesIO(
                json.dumps({"jobs": {"count": 2, "job": [job, dict(job, active=0)]}}).encode()
            )
            resp.status = 200
            return resp

        conn.return_value.getresponse.side_effect = reply
        result = search.discover(CONFIG, ["saramin"], 0, self.data)
        read.assert_not_called()
        self.assertEqual(result["searches"][0]["method"], "api")
        self.assertEqual(len(result["items"]), 1)
        self.assertNotIn("private-fixture", json.dumps(result))
        self.assertIn("sort=pd", conn.return_value.request.call_args.args[1])

    @patch.object(search, "read_page", return_value=listing())
    @patch.object(search, "api_rows", side_effect=ValueError("private-fixture"))
    def test_api_failure_falls_back_once(self, api, read):
        os.environ["SARAMIN_ACCESS_KEY"] = "private-fixture"
        result = search.discover(CONFIG, ["saramin"], 0, self.data)
        api.assert_called_once()
        self.assertEqual(read.call_count, 2)
        self.assertEqual(result["searches"][0]["api_error"], "ValueError")
        self.assertNotIn("private-fixture", json.dumps(result))

    def test_wrong_sort_or_missing_page_is_not_empty(self):
        with self.assertRaises(ValueError):
            search.saramin_list(listing().replace("RD", "RL"))
        with self.assertRaises(ValueError):
            search.saramin_list(listing(0))
        self.assertEqual(search.saramin_list(listing(0) + "총 0건"), [])

    @patch.object(search, "browser_links", return_value=[])
    def test_wanted_checks_configured_filters(self, links):
        page = Mock()
        page.goto.return_value.status = 200
        page.locator.return_value.inner_text.return_value = "sample"
        with self.assertRaisesRegex(ValueError, "missing_wanted_filters"):
            search.wanted(page, CONFIG)
        links.assert_not_called()
        search.wanted(page, dict(CONFIG, wanted_filters=["지역 예시", "직무 예시"]))
        self.assertEqual(
            [c.kwargs["name"] for c in page.get_by_role.call_args_list],
            ["지역 예시", "직무 예시", "신입~1년"],
        )
        links.assert_called_once()

    def test_blocked_sites_do_not_click_or_claim_empty(self):
        page = Mock()
        page.url = "https://www.jobkorea.co.kr/jkConfirm.aspx"
        with self.assertRaisesRegex(ValueError, "verification_required"):
            search.jobkorea(page, {"jobkorea": {}})
        page.get_by_role.assert_not_called()
        page.goto.return_value.status = 403
        with self.assertRaisesRegex(ValueError, "http_403"):
            search.wanted(page, CONFIG)

    @patch.object(
        search,
        "browser_search",
        side_effect=[
            ValueError("verification_required"),
            [dict(url="https://www.wanted.co.kr/wd/1", listing="QA")],
        ],
    )
    def test_one_site_failure_does_not_hide_other_site(self, browser):
        report = search.discover(CONFIG, ["jobkorea", "wanted"], 0, self.data)
        self.assertEqual([r["status"] for r in report["searches"]], ["error", "ok"])
        self.assertEqual(report["items"][0]["status"], "needs_body")

    def test_empty_extraction_recovers_duties_only(self):
        lines = ["📋 주요업무", "• 제품 검수", "• 개발팀 소속", "자격요건", "• 신입"]
        self.assertEqual(analyze_posting.duty_bullets(lines), [{"line": 2, "parts": [lines[1]]}])
        self.assertFalse(analyze_posting.duty_bullets(lines[3:]))
