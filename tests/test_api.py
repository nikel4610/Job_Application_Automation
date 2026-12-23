import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from src import analyze_posting as engine, job_store
from src.api import app


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(engine, "DATA", self.root))
        self.profile = self.enterContext(patch.object(engine, "load_profile", return_value=({}, {}, {})))
        self.run_analysis = self.enterContext(patch.object(engine, "analyze"))
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")
        )
        self.data = {"url": "https://www.wanted.co.kr/wd/123", "text": "회사\n개발자\nPython 필수"}

    async def post(self, status, detail=None):
        response = await self.client.post("/analyze", json=self.data)
        self.assertEqual(response.status_code, status, response.text)
        if detail:
            self.assertEqual(response.json()["detail"], detail)
        return response.json()

    async def test_progress_is_read_only_and_reports_live_stage(self):
        response = await self.client.get("/daily/progress")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["stage"], "not_started")
        with patch("src.daily.current_stage", "search"):
            response = await self.client.get("/daily/progress")
        self.assertEqual(response.json()["stage"], "search")
        self.assertEqual(response.json()["total"], 0)
        self.assertFalse(list(self.root.iterdir()))

    async def test_empty_and_invalid(self):
        self.data["text"] = "  "
        await self.post(422, "empty_body")
        self.data["text"] = "회사\n개발자"
        await self.post(422, "empty_body")
        self.profile.assert_not_called()

    async def test_multi_role_before_model(self):
        self.data["text"] = "회사\n전부문 채용\n개발 및 영업"
        await self.post(422, "review_roles")
        self.profile.assert_not_called()
        self.run_analysis.assert_not_called()

    async def test_holdout(self):
        (self.root / "evaluation_split.json").write_text('{"holdout":[{"id":123}]}')
        await self.post(409, "reserved")
        self.assertFalse((self.root / "jobs.sqlite3").exists())

    async def test_exclusions(self):
        with job_store.database(self.root) as db:
            job_store.save_job(db, dict(self.data, platform="wanted", id="123", collected_at=job_store.now()))
            job_store.set_status(db, ("wanted", "123"), "지원 완료")
        await self.post(409, "applied")
        self.data["url"] = "https://www.wanted.co.kr/wd/124"
        self.data["text"] += "\n마감일 2020-01-01 12:00"
        await self.post(409, "closed")
        self.profile.assert_not_called()

    async def test_model_failure(self):
        self.run_analysis.side_effect = RuntimeError("Ollama HTTP 500")
        await self.post(502, "model_error")

    async def test_response(self):
        path = self.root / "report.json"
        prediction = dict(recommendation="A", review_queue={"필수": []})
        evidence = {"conditions": {"1": {}}, "references": {}}
        path.write_text(json.dumps(dict(prediction=prediction, evidence=evidence, prompts="private")))
        self.run_analysis.return_value = path
        result = await self.post(200)
        self.profile.assert_called_once_with("extended")
        self.assertEqual(result["prediction"], prediction)
        self.assertEqual(result["evidence"], evidence)
        self.assertNotIn("prompts", result)

    async def test_status_changes_during_analysis(self):
        def apply(*args, **kwargs):
            with job_store.database(self.root) as db:
                job_store.set_status(db, ("wanted", "123"), "지원 완료")

        self.run_analysis.side_effect = apply
        await self.post(409, "applied")

    async def test_retry_uses_original_revision(self):
        self.data["collected_at"] = "2025-01-01T00:00:00+09:00"
        self.run_analysis.side_effect = TimeoutError()
        await self.post(504, "model_timeout")
        del self.data["collected_at"]
        await self.post(504, "model_timeout")
        first, second = self.run_analysis.call_args_list
        self.assertEqual(first.args[0], second.args[0])
        with job_store.database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM revisions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM reports").fetchone()[0], 0)
