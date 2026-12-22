import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import analyze_posting as analyzer
from src import job_store as jobs
from src.collection import ingest as collector
from src.collection.sources import normalize


class JobStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.root = self.data / "collected"
        self.key = ("saramin", "123")
        self.job = normalize(
            dict(
                url="https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=123",
                collected_at="2026-01-01T12:00:00+09:00",
                text="가상기업\n테스트 직무\n필수: SQL\n상시채용",
            )
        )
        collector.store(self.job, self.root)

    def report(self, name="01", decision="지원", profile="extended", job=None):
        path = self.data / "results" / "saramin" / "123" / (name + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                dict(
                    source=job or self.job,
                    model="test",
                    profile={"kind": profile},
                    prediction=dict(
                        decision=decision,
                        recommendation="automation",
                        reason="검사",
                        checks=["원문 확인"],
                    ),
                )
            ),
            encoding="utf8",
        )
        return path

    def test_restart_history_and_idempotence(self):
        self.report()
        self.report("02", "보류")
        self.report("03", profile="basic")
        for _ in range(2):
            with jobs.database(self.data) as db:
                jobs.sync(db, self.data)
        with jobs.database(self.data) as db:
            record = jobs.history(db, self.key)
            self.assertEqual(len(record["reports"]), 3)
            self.assertEqual(len(record["revisions"]), 1)
            self.assertEqual(record["reports"][0]["prediction"]["checks"], ["원문 확인"])
            self.assertEqual(list(jobs.listing(db))[0]["decision"], "보류")
            self.assertFalse(list(jobs.listing(db, True)))

    def test_changes_retire_old_recommendations_and_analysis_reads_revision(self):
        self.report()
        with jobs.database(self.data) as db:
            jobs.sync(db, self.data)
            self.assertEqual(len(list(jobs.listing(db, True))), 1)
        updated = dict(
            self.job, collected_at="2026-02-02T12:00:00+09:00", text=self.job["text"] + "\n추가"
        )
        for row, expected in [(updated, "changed"), (updated, "duplicate"), (self.job, "stale")]:
            self.assertEqual(collector.store(row, self.root)[0], expected)
        with jobs.database(self.data) as db:
            jobs.sync(db, self.data)
            self.assertEqual(len(jobs.history(db, self.key)["revisions"]), 2)
            self.assertEqual(list(jobs.listing(db))[0]["status"], "수정")
            self.assertFalse(list(jobs.listing(db, True)))
        with (
            patch.object(analyzer, "DATA", self.data),
            patch.object(analyzer, "load_profile", return_value=({}, {}, {})),
            patch.object(analyzer, "analyze") as call,
        ):
            analyzer.main(["123", "--platform", "saramin"])
            self.assertEqual(call.call_args.args[0], updated)

    def test_applied_is_not_recommended_even_after_update_or_closure(self):
        self.report()
        with jobs.database(self.data) as db:
            jobs.sync(db, self.data)
            for stage in jobs.STAGES:
                jobs.set_status(db, self.key, stage)
                jobs.set_status(db, self.key, stage)
                self.assertEqual(bool(list(jobs.listing(db, True))), stage in jobs.STAGES[:3])
        updated = dict(
            self.job, text=self.job["text"] + "\n수정", collected_at="2026-02-01T12:00:00+09:00"
        )
        collector.store(updated, self.root)
        self.report("02", job=updated)
        with jobs.database(self.data) as db:
            jobs.sync(db, self.data)
            self.assertFalse(list(jobs.listing(db, True)))
            jobs.set_status(db, self.key, "마감")
        with jobs.database(self.data) as db:
            row = list(jobs.listing(db))[0]
            self.assertEqual((row["status"], row["stage"]), ("마감", "최종 결과"))
            self.assertEqual(len(jobs.history(db, self.key)["events"]), 7)

    def test_gate_before_load_and_model(self):
        with jobs.database(self.data) as db:
            jobs.set_status(db, self.key, "지원 완료")
        with (
            patch.object(analyzer, "DATA", self.data),
            patch.object(analyzer, "load_profile") as load,
            patch("sys.stderr", new_callable=io.StringIO),
        ):
            with self.assertRaises(SystemExit):
                analyzer.main(["123", "--platform", "saramin"])
            load.assert_not_called()

    def test_deadline_boundary_and_unknown(self):
        self.assertIsNone(jobs.deadline("채용시 마감"))
        self.assertIsNone(jobs.deadline("접수기간 : 다음 주"))
        self.assertEqual(jobs.deadline("마감일 2026.12.31 24:00"), "2027-01-01T00:00:00+09:00")
        updated = dict(self.job, text="회사\n직무\n마감일 2026.07.01 13:00")
        collector.store(updated, self.root)
        self.report(job=updated)
        with jobs.database(self.data) as db:
            jobs.sync(db, self.data)
            self.assertTrue(list(jobs.listing(db, True, "2026-07-01T12:59:59+09:00")))
            self.assertFalse(list(jobs.listing(db, True, "2026-07-01T13:00:00+09:00")))
            self.assertEqual(list(jobs.listing(db, at="2026-07-01T13:00:01+09:00"))[0]["status"], "마감")

    def test_access_error_and_closed_page(self):
        path = self.data / "123.html"
        path.write_text("접속 오류", encoding="utf8")
        self.assertEqual(next(collector.collect([path], self.root))["status"], "error")
        with jobs.database(self.data) as db:
            self.assertEqual(list(jobs.listing(db))[0]["status"], "신규")
        path.write_text(
            '<title>[가상] 직무 - 사람인</title><div class="jv_summary"></div>'
            '<div class="jv_detail"><div class="user_content jobsViewDetail_123"></div></div>'
            '<div class="jv_howto">마감된 공고</div>',
            encoding="utf8",
        )
        self.assertEqual(next(collector.collect([path], self.root))["status"], "closed")
        with jobs.database(self.data) as db:
            self.assertEqual(list(jobs.listing(db))[0]["status"], "마감")
            jobs.set_status(db, self.key, "접수 중")
            self.assertEqual(list(jobs.listing(db))[0]["status"], "신규")

    def test_separate_platforms_and_transaction_rollback(self):
        collector.store(
            dict(self.job, platform="wanted", url="https://www.wanted.co.kr/wd/123"), self.root
        )
        with self.assertRaises(ValueError), jobs.database(self.data) as db:
            jobs.set_status(db, self.key, "면접")
            jobs.set_status(db, self.key, "bad")
        with jobs.database(self.data) as db:
            self.assertEqual(jobs.current(db, self.key)["stage"], "미검토")
            jobs.set_status(db, self.key, "지원 완료")
            self.assertEqual(jobs.current(db, ("wanted", "123"))["stage"], "미검토")
