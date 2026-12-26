import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from src import daily, job_store


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(daily.engine, "DATA", self.root))
        (self.root / "search_config.json").write_text("{}")
        self.now = datetime(2026, 12, 22, 11, 30, tzinfo=job_store.KST)
        self.search = self.enterContext(patch.object(daily, "discover"))
        self.search.return_value = {"searches": [{"status": "ok"}], "items": []}
        self.enterContext(patch.object(daily, "check_model"))
        self.toast = self.enterContext(patch.object(daily, "notify"))
        self.analyze = self.enterContext(patch("src.api.analyze"))

    def add(self, number):
        job = dict(platform="saramin", id=number, career="", company="회사", role="직무",
                   text="회사\n직무\n공고", url="https://www.saramin.co.kr/job-search/view?rec_idx="+number,
                   collected_at=job_store.now(), status="known")
        with job_store.database(self.root) as db:
            job_store.save_job(db, job)
        self.search.return_value["items"].append(job)

    def run_step(self, action):
        return daily.step(action, self.now)["next"]

    def test_review_roles_precedes_cached_analysis(self):
        self.add("1")
        self.run_step("collect")
        item = {"source": '{"text":"회사\\n각 부문별 채용"}', "version": "1"}
        with patch.object(job_store, "current", return_value=item), patch.object(job_store, "blocked", return_value=None), \
                patch.object(daily, "analyzed", return_value=True):
            self.assertEqual(self.run_step("next"), "finish")
        snapshot = daily.snapshot(self.root, "2026-12-22")
        self.assertEqual((snapshot["issues"], snapshot["review_roles"], snapshot["done"]), (1, 1, 0))
        self.analyze.assert_not_called()

    def test_late_start_restart_and_repeat(self):
        self.assertEqual(daily.step("collect", self.now.replace(hour=9))["reason"], "early")
        self.search.assert_not_called()
        self.add("1")
        self.add("2")
        self.assertEqual(self.run_step("collect"), "next")
        self.assertEqual(self.run_step("next"), "next")
        self.assertEqual(self.run_step("collect"), "next")
        self.assertEqual(self.run_step("next"), "finish")
        self.assertEqual(self.run_step("finish"), "stop")
        self.assertEqual(self.run_step("collect"), "stop")
        self.assertEqual([c.args[0].url[-1] for c in self.analyze.call_args_list], ["1", "2"])
        self.toast.assert_called_once()
        self.search.assert_called_once()

    def test_excluded_and_reserved(self):
        self.add("1")
        self.add("2")
        with job_store.database(self.root) as db:
            job_store.set_status(db, ("saramin", "1"), "지원 완료")
        (self.root / "evaluation_split.json").write_text('{"holdout":[{"id":"2"}]}')
        self.assertEqual(self.run_step("collect"), "finish")
        self.analyze.assert_not_called()

    def test_search_failure_is_not_empty(self):
        self.search.return_value["searches"][0]["status"] = "error"
        with self.assertRaises(HTTPException):
            self.run_step("collect")
        self.toast.assert_not_called()
        self.assertFalse((self.root / "daily/2026-12-22.json").exists())

    def test_notification_retry(self):
        self.now = self.now.replace(hour=10, minute=0)
        self.assertEqual(self.run_step("collect"), "finish")
        self.toast.side_effect = OSError()
        with self.assertRaises(OSError):
            self.run_step("finish")
        self.toast.side_effect = None
        self.assertEqual(self.run_step("collect"), "finish")
        self.assertEqual(self.run_step("finish"), "stop")
        self.search.assert_called_once()

    def test_bounded_retry(self):
        self.add("3")
        self.analyze.side_effect = HTTPException(502, "model_error")
        self.run_step("collect")
        self.assertEqual(self.run_step("next"), "next")
        self.assertEqual(self.run_step("next"), "finish")
        self.run_step("finish")
        self.assertEqual(self.toast.call_args.args[2], 1)


    def test_transport_retry_stops_after_second_failure(self):
        self.add("3")
        self.analyze.side_effect = [HTTPException(502, "match:IncompleteRead"),
                                    HTTPException(502, "review:ConnectionRefusedError")]
        self.run_step("collect")
        self.assertEqual(self.run_step("next"), "next")
        self.assertEqual(self.run_step("next"), "finish")
        self.assertEqual(self.analyze.call_count, 2)

    def test_report_and_saved_analysis_recovery(self):
        self.add("4")
        self.run_step("collect")
        with job_store.database(self.root) as db:
            db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?)",
                       ("saramin", "4", 1, "a.json", "fake", "extended",
                        '{"decision":"지원","recommendation":"automation"}'))
        self.assertEqual(self.run_step("next"), "finish")
        self.analyze.assert_not_called()
        self.run_step("finish")
        path = self.root / "daily/2026-12-22.txt"
        result = path.read_text(encoding="utf-8-sig")
        self.assertIn("회사 | 직무", result)
        self.assertIn("지원 · automation", result)
        self.assertIn("rec_idx=4", result)
        self.toast.assert_called_once_with(path, 1, 0)

    def test_busy_and_early(self):
        with daily.lock:
            self.assertEqual(daily.daily("collect", "daily")["reason"], "busy")
        self.search.assert_not_called()

    def test_model_unavailable_keeps_job_pending(self):
        self.add("5")
        self.run_step("collect")
        with patch.object(daily, "check_model", side_effect=HTTPException(503)):
            with self.assertRaises(HTTPException):
                self.run_step("next")
        self.assertEqual(self.run_step("collect"), "next")
        self.analyze.assert_not_called()

    def test_fetch_overlaps_analysis_and_is_not_repeated(self):
        from threading import Event

        self.add("1")
        second = dict(self.search.return_value["items"][0], id="2", status="needs_body",
                      url="https://www.saramin.co.kr/job-search/view?rec_idx=2")
        self.search.return_value["items"].append(second)
        self.run_step("collect")
        analyzing, stored = Event(), Event()

        def fetch(items, limit, root):
            self.assertTrue(analyzing.wait(3))
            with job_store.database(root) as db:
                job_store.save_job(db, second)
            items[0]["status"] = "new"
            stored.set()

        def analyze(posting):
            analyzing.set()
            self.assertTrue(stored.wait(3))

        self.analyze.side_effect = analyze
        with patch.object(daily, "fetch_details", side_effect=fetch) as request:
            self.assertEqual(self.run_step("next"), "next")
            self.assertEqual(self.run_step("next"), "finish")
            request.assert_called_once()
        self.assertEqual(self.analyze.call_count, 2)

    def test_refresh_duplicate_and_confirm_closure(self):
        from src.collection import site_search
        from src.export_obsidian import open_jobs

        self.add("1")
        self.add("2")
        with job_store.database(self.root) as db:
            for num in ("1", "2"):
                db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?)",
                           ("saramin", num, 1, "a.json", "test", "extended",
                            '{"decision":"지원","recommendation":"automation"}'))
        self.search.return_value["items"] *= 2
        self.run_step("collect")
        closed = ('<div class="jv_detail"><div class="user_content jobsViewDetail_1"></div></div>'
                  '<div class="jv_howto">접수 종료</div>').encode()
        def fetch(url):
            if url.endswith("=1"):
                return closed
            raise OSError("offline")

        with patch.object(site_search, "read_page", side_effect=fetch) as read, \
                patch.object(site_search.time, "sleep"):
            self.assertEqual(self.run_step("next"), "next")
            self.assertEqual(self.run_step("next"), "finish")
            self.assertEqual(read.call_count, 2)
        self.analyze.assert_not_called()
        rows = open_jobs(self.root, job_store.now())
        self.assertEqual(len(rows), 1)
        self.assertIn("rec_idx=2)", rows[0])
        with job_store.database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reports").fetchone()[0], 2)

    def test_unchanged_recommendation_is_not_analyzed_or_notified_again(self):
        self.add("1")
        with job_store.database(self.root) as db:
            db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?)",
                       ("saramin", "1", 1, "a.json", "test", "extended",
                        '{"decision":"지원","recommendation":"automation"}'))
        self.search.return_value["items"].clear()
        self.assertEqual(self.run_step("collect"), "next")
        with patch.object(daily, "fetch_details",
                          side_effect=lambda items, limit, root: items[0].update(status="duplicate")):
            self.assertEqual(self.run_step("next"), "finish")
        self.analyze.assert_not_called()
        self.run_step("finish")
        self.assertEqual(self.toast.call_args.args[1], 0)

    def test_access_limit_during_prefetch_preserves_finished_row(self):
        self.add("1")
        self.search.return_value["items"].append(dict(id="2", status="needs_body", career=""))
        self.run_step("collect")
        def limited(items, limit, root):
            items[0].update(status="detail_error", reason="HTTP Error 429: retry later")
        with patch.object(daily, "fetch_details", side_effect=limited):
            with self.assertRaises(HTTPException) as error:
                self.run_step("next")
            self.assertEqual(error.exception.detail, "detail_access_limited")
        import json
        queue = json.loads((self.root / "daily/2026-12-22.json").read_text(encoding="utf8"))["queue"]
        self.assertEqual([r["status"] for r in queue], ["done", "pending"])
        self.analyze.assert_called_once()

    def test_progress_counts_and_no_retry_on_invalid_source(self):
        self.add("1")
        self.add("2")
        self.run_step("collect")
        self.analyze.side_effect = HTTPException(502, "source:empty")
        self.assertEqual(self.run_step("next"), "next")
        state = daily.snapshot(self.root, "2026-12-22")
        self.assertEqual((state["failed"], state["remaining"], state["percent"]), (1, 1, 50))
        self.analyze.side_effect = None
        self.assertEqual(self.run_step("next"), "finish")
        self.run_step("finish")
        state = daily.snapshot(self.root, "2026-12-22")
        self.assertEqual((state["stage"], state["done"], state["percent"]), ("completed", 1, 100))
        self.assertEqual(self.analyze.call_count, 2)

    def test_mixed_fetches_before_deciding_and_preserves_evidence(self):
        from src.collection import site_search
        import http.client
        import json
        self.search.return_value["items"] = [
            dict(id=str(n), status="needs_body", career="신입 · 정규직 외") for n in (1, 2, 3)]
        self.run_step("collect")
        def page(n, place, employment):
            return f"""<title>[가상] 개발자 - 사람인</title>
            <div class="jv_summary">근무지역<b>{place}</b></div>
            <div class="jv_detail"><div class="user_content jobsViewDetail_{n}">
            <p>담당업무</p><p>데이터 수집과 검증, 서버 개발 및 장애 처리와 배포 자동화를 담당합니다.</p>
            <p>고용형태 : {employment}</p><p>지원자격은 경력 무관입니다.</p></div></div>
            <div class="jv_howto">채용시 마감 지원방법 지원서 제출</div>""".encode()
        pages = [http.client.RemoteDisconnected(), page(1, "서울", "계약직(정규직 전환 가능), 정규직"),
                 page(2, "서울", "계약직(정규직 전환 가능)"), page(3, "제주", "정규직, 계약직")]
        with patch.object(site_search, "read_page", side_effect=pages) as fetch, patch.object(site_search.time, "sleep"):
            self.assertEqual(self.run_step("next"), "next")
            self.assertEqual(self.run_step("next"), "finish")
            self.assertEqual(fetch.call_count, 4)
        queue = json.loads((self.root / "daily/2026-12-22.json").read_text(encoding="utf8"))["queue"]
        self.assertEqual([r["status"] for r in queue], ["done", "review_employment", "excluded"])
        self.assertIn("정규직", queue[0]["regular_evidence"])
        self.assertTrue(all((self.root / r["source"]).exists() for r in queue))
        self.analyze.assert_called_once()

    def test_regular_header_does_not_override_conditional_offer(self):
        from src.collection import site_search
        from src.collection.sources import conversion_notice
        notice = "두 달간 계약 근무 후 정규직 전환 여부 심사"
        page = f"""<title>[가상] 엔지니어 - 사람인</title>
        <div class="jv_summary">근무형태<b>정규직</b>근무지역<b>서울</b></div>
        <div class="jv_detail"><div class="user_content jobsViewDetail_1">
        <p>담당업무</p><p>데이터 수집과 검증, 서버 개발 및 장애 처리와 배포 자동화를 담당합니다.</p>
        <p>근무형태</p><p>{notice}</p></div></div>
        <div class="jv_howto">채용시 마감 지원방법 지원서 제출</div>""".encode()
        item = dict(platform="saramin", id="1", status="needs_body", career="신입 · 정규직")
        with patch.object(site_search, "read_page", return_value=page), patch.object(site_search.time, "sleep"):
            site_search.fetch_details([item], 1, self.root)
        self.assertEqual(item["status"], "review_employment")
        self.assertEqual(conversion_notice("근무형태\n" + notice), notice)
        self.assertFalse(conversion_notice("정규직(수습 3개월)"))
        self.assertFalse(conversion_notice("정규직, 계약직(정규직 전환 가능)"))

    def test_model_starts_late_without_recollecting(self):
        self.add("1")
        self.run_step("collect")
        daily.check_model.side_effect = [HTTPException(503, "model_unavailable"), None]
        with patch.object(daily.time, "sleep") as sleep, patch.object(subprocess, "Popen") as start:
            self.assertEqual(self.run_step("next"), "finish")
        start.assert_not_called()
        sleep.assert_called_once_with(15)
        self.search.assert_called_once()
        self.analyze.assert_called_once()

    def test_stopped_ollama_starts_once_and_resumes(self):
        self.add("1")
        self.run_step("collect")
        error = HTTPException(503, "model_unavailable")
        error.__cause__ = ConnectionRefusedError()
        daily.check_model.side_effect = [error, error, None]
        with patch.object(daily.time, "sleep"), patch.object(subprocess, "Popen") as start:
            self.assertEqual(self.run_step("next"), "finish")
        start.assert_called_once()
        self.assertEqual(start.call_args.args[0][1], "serve")
        self.assertEqual(start.call_args.kwargs["env"]["OLLAMA_HOST"], "127.0.0.1:11434")
        self.search.assert_called_once()
        self.analyze.assert_called_once()
