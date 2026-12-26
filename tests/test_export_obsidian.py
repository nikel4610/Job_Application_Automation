import json
import tempfile
import unittest
from pathlib import Path

from src import job_store
from src.export_obsidian import export, open_jobs, write_note


class ExportTests(unittest.TestCase):
    def test_partial_complete_and_personal_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            career = root / "20-Areas/Career"
            career.mkdir(parents=True)
            daily = root / "daily"
            daily.mkdir()
            day = "2026-12-22"
            folder = career / "채용공고" / day
            resume = folder / (day + " 이력서 추천.md")
            search = folder / (day + " 수집 결과.md")
            items = [dict(id="12", company="A|B", role="개발", status="needs_body"),
                     dict(id="13", company="다른 회사", role="운영", status="known")]
            (daily / (day + "-search.json")).write_text(json.dumps(
                {"items": items, "searches": [{"status": "ok"}]}))
            state = daily / (day + ".json")
            state.write_text(json.dumps({"queue": [{"id": "12", "status": "pending"}]}))
            with job_store.database(root) as db:
                job_store.save_job(db, dict(items[0], platform="saramin", text="개발 직무", url="https://www.saramin.co.kr/job-search/view?rec_idx=12",
                                            collected_at=job_store.now()))
            export(root, root)
            self.assertIn("검색 2건 · 처리 대상 1건", search.read_text(encoding="utf8"))
            self.assertIn(r"A\|B", search.read_text(encoding="utf8"))
            with resume.open("a", encoding="utf8") as stream:
                stream.write("내 메모")
            with job_store.database(root) as db:
                pred = {"decision": "검토 후 지원", "recommendation": "data_engineer",
                        "resume_basis": [{"line": 3, "quote": "원천 데이터 정제"}],
                        "review_queue": {"필수 확인": [{"quote": "조건", "reasons": ["근거"]}]}}
                db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?)",
                           ("saramin", "12", 1, "test.json", "fake", "extended", json.dumps(pred)))
            state.write_text(json.dumps({"queue": [{"id": "12", "version": 1, "status": "done"}],
                                         "completed": job_store.now()}))
            export(root, root)
            out = resume.read_text(encoding="utf8")
            self.assertIn("데이터 엔지니어", out)
            self.assertIn("조건 (근거)", out)
            self.assertIn("원천 데이터 정제", out)
            self.assertTrue(out.endswith("내 메모"))
            stamp = resume.stat().st_mtime_ns
            export(root, root)
            self.assertEqual(stamp, resume.stat().st_mtime_ns)
            with job_store.database(root) as db:
                job_store.set_status(db, ("saramin", "12"), "지원 완료")
            export(root, root)
            self.assertIn("보류 및 추천 제외 1건", resume.read_text(encoding="utf8"))
            pred.update(decision="보류", hold_reason="지원 전 교육 이수 여부 확인", compared_sections=["experience"])
            with job_store.database(root) as db:
                db.execute("UPDATE reports SET prediction=? WHERE number='12'", (json.dumps(pred),))
            export(root, root)
            self.assertIn(pred["hold_reason"], resume.read_text(encoding="utf8"))
            self.assertIn("이력서 비교에 참고한 업무 · 지원 추천 제외", resume.read_text(encoding="utf8"))

    def test_manual_note_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.md"
            path.write_text("user")
            with self.assertRaises(ValueError):
                write_note(path, "2026-12-22", ["generated"])
            self.assertEqual(path.read_text(), "user")


    def test_deadlines_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with job_store.database(root) as db:
                for num, cutoff in (("1", "마감일 2027-01-01 18:00"), ("2", "채용 시 마감"),
                                    ("3", "마감일 2026-12-23 13:00")):
                    job = dict(platform="saramin", id=num, company="회사", role="개발자",
                               text="회사\n개발자\n" + cutoff, collected_at=job_store.now(),
                               url="https://www.saramin.co.kr/job-search/view?rec_idx=" + num)
                    job_store.save_job(db, job)
                    for filename in ("old.json", "new.json"):
                        db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?)",
                                   ("saramin", num, 1, filename, "test", "extended",
                                    '{"decision":"지원","recommendation":"automation"}'))
            rows = open_jobs(root, "2026-12-23T12:59:59+09:00")
            self.assertEqual(len(rows), 3)
            self.assertIn("2026-12-23 13:00", rows[0])
            self.assertIn("채용 시 마감", rows[-1])
            self.assertEqual(open_jobs(root, "2026-12-23T13:00:00+09:00"), rows[1:])
