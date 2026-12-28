import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import analyze_posting
from src.collection import ingest, sources


def sample(number=123):
    return dict(
        url=f"https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={number}",
        collected_at="2026-01-01T11:00:00+09:00",
        text="(주)가상\n품질 관리\n업무  점검",
    )


class CollectorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.root = self.path / "collected"

    def test_same_platform_identity_and_changes(self):
        row = sources.normalize(sample())
        self.assertEqual(ingest.store(row, self.root), ("new", []))
        target = self.root / "saramin/123.json"
        before = target.read_bytes()
        mobile = sources.normalize(
            dict(sample(), url="https://m.saramin.co.kr/job-search/view?a=b&rec_idx=123")
        )
        self.assertEqual(ingest.store(mobile, self.root)[0], "duplicate")
        self.assertEqual(ingest.store(dict(row, text="변경"), self.root)[0], "changed")
        self.assertEqual(before, target.read_bytes())

    def test_reposts_are_kept_and_similar_roles_are_not_merged(self):
        ingest.store(sources.normalize(sample()), self.root)
        item = sources.normalize(dict(sample(124), text="가상\n품질관리\n새 공고"))
        self.assertEqual(ingest.store(item, self.root), ("new", ["saramin/123"]))
        other = sources.normalize(dict(sample(125), text="가상\n품질기획\n다른 업무"))
        self.assertEqual(ingest.store(other, self.root), ("new", []))
        for url in ["https://www.wanted.co.kr/wd/123", "https://www.jobkorea.co.kr/Recruit/GI_Read/123"]:
            self.assertEqual(
                ingest.store(sources.normalize(dict(sample(), url=url)), self.root)[0], "new"
            )
        self.assertEqual(len(list(self.root.glob("*/123.json"))), 3)

    def test_manual_and_existing_analyzer(self):
        path = self.path / "manual.json"
        path.write_text(json.dumps(dict(sample(), manual={"decision": "private"})), encoding="utf8")
        report = list(ingest.collect([path], self.root))
        self.assertEqual(report[0]["status"], "new")
        with (
            patch.object(analyze_posting, "DATA", self.path),
            patch.object(analyze_posting, "load_profile", return_value=({}, {}, {})),
            patch.object(analyze_posting, "analyze") as call,
        ):
            analyze_posting.main(["123", "--platform", "saramin"])
            row, _, folder, _ = call.call_args.args
            self.assertNotIn("manual", row)
            self.assertEqual(row["collected_at"], sample()["collected_at"])
            self.assertEqual(row["url"], sample()["url"])
            self.assertEqual(row["text"].splitlines()[-1], "업무 점검")
            self.assertEqual(folder, self.path / "results/saramin/123")

    def test_invalid_or_unverified_inputs(self):
        for item in [
            dict(sample(), text="  "),
            dict(sample(), text="회사\n직무"),
            dict(sample(), collected_at="2026-01-01"),
            dict(sample(), url="https://wanted.co.kr.example.org/wd/123"),
            dict(sample(), url=sample()["url"] + "&rec_idx=999"),
        ]:
            with self.assertRaises(ValueError):
                sources.normalize(item)

    def test_html_status_and_sections(self):
        page = """<title>[가상] 업무 담당(D-1) - 사람인</title>
        <div class="jv_summary"><dt>학력</dt><dd>무관</dd></div>
        <div class="jv_detail"><div class="user_content jobsViewDetail_123">{}</div></div>
        <div class="jv_howto">채용시 마감 지원방법 지원서 제출 담당자 이름</div>"""
        path = self.path / "123.html"
        path.write_text(page.format("<img src='poster'>"), encoding="utf8")
        self.assertEqual(list(ingest.collect([path], self.root))[0]["reason"], "manual_body_required")
        text = "<p>담당업무</p><p>신규 제품 품질 시험과 운영 현황 점검 및 오류 보고</p><h4>우대사항</h4><p>관련 업무 경험이 있는 분을 우대합니다.</p>"
        path.write_text(page.format(text), encoding="utf8")
        row = sources.saramin_html(path)
        self.assertIn("우대사항\n관련 업무", row["text"])
        self.assertNotIn("담당자", row["text"])
        path.write_text(page.format(text).replace("채용시 마감", "마감된 공고"), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "closed"):
            sources.saramin_html(path)

        path.write_text(page.format(text).replace("채용시 마감", "접수기간 및 방법 마감되었습니다."), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "closed"):
            sources.saramin_html(path)

    def test_employment_conflict(self):
        self.assertFalse(sources.employment_conflict(
            "개발자", "정규직", "고용 형태: 정규직(수습기간 3개월)\n근무 형태와 시간: 주 5일 출근"))
        for role, header, body in [
            ("계약직 개발자", "정규직", "고용형태: 정규직"),
            ("개발자", "정규직", "고용형태: 계약직"),
            ("개발자", "인턴", "고용형태: 정규직"),
            ("개발자", "정규직", "고용형태: 협의"),
        ]:
            self.assertTrue(sources.employment_conflict(role, header, body))
        self.assertFalse(sources.employment_conflict("개발자", "정규직", "고용형태: 정규직(수습 3개월)"))

    def test_conditional_employment(self):
        for text in ("계약직 3개월 후 정규직 채용 여부 결정", "계약직 3개월\n평가 후 정규직 전환",
                     "수습계약 종료 후 정규직 전환 여부 검토", "인턴 종료 후\n정규직 전환 가능",
                     "계약직 3개월 후 정규직 전환 가능"):
            self.assertTrue(sources.conversion_notice(text), text)
        for text in ("정규직 입사 후 수습 3개월", "정규직, 계약직(정규직 전환 가능)"):
            self.assertFalse(sources.conversion_notice(text))

    def test_ambiguous_work_types(self):
        for detail in ("고용형태 : 정규직 전환 가능", "고용형태 : 비정규직", "직무별 고용형태 : 정규직",
                       "담당업무\n개발\n고용형태 : 정규직\n담당업무\n영업\n고용형태 : 계약직"):
            self.assertFalse(sources.regular_evidence(detail))

    def test_role_specific_employment(self):
        text = "개발자 : 정규직\n운영자 : 계약직"
        self.assertEqual(sources.regular_evidence(text, "개발자"), "개발자 : 정규직")
        self.assertFalse(sources.regular_evidence(text, "운영자"))
        self.assertFalse(sources.regular_evidence(text, "개발자 및 운영자"))
