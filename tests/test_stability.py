import io
import json
import unittest
from unittest.mock import patch

from src import job_store
from src.analysis import conditions, evidence_checks, ollama


class StabilityTests(unittest.TestCase):
    def test_medical_imaging_does_not_establish_video_production(self):
        row = dict(group="duties", part="유튜브 영상 제작")
        self.assertTrue(evidence_checks.work_gap(row, ["의료 영상 변환 모델 제작"]))
        self.assertIsNone(evidence_checks.work_gap(row, ["유튜브 동영상 직접 제작"]))
    def test_wrapped_qualifications(self):
        lines = ["이런 분들을", "찾고 있어요.", "ㆍPython 또는", "C++ 개발 경험",
                 "ㆍ협업 역량", "이런 경험이", "있으시면", "더욱 좋아요.",
                 "ㆍ운영 경험", "합류 여정을", "안내드립니다.", "ㆍ면접"]
        p = dict(required=[], preferred=[], additional=[], duties=[dict(line=4, parts=[lines[3]])])
        conditions.restore_explicit_sections(p, lines)
        self.assertEqual([r["line"] for r in p["required"]], [3, 5])
        self.assertEqual([r["line"] for r in p["preferred"]], [9])
        self.assertFalse(p["duties"])
        self.assertEqual(conditions.work_context(p, lines)[3], [3, 4])

    def test_multi_site_table(self):
        from src.analyze_posting import source_issue
        lines = ["회사", "채용", "사업장", "모집부문", "경력 구분", "담당 업무", "자격 및 우대 사항", "근무지",
                 "서울", "개발", "신입", "부산", "영업", "경력"]
        self.assertEqual(source_issue(lines), "review_roles")

    def test_nested_bullets_and_word_fragments(self):
        lines = ["주요업무", "- 데이터 운영", "ㄴ 오류를 분석합니다.", "자격요건",
                 "- 복잡한 업무를 분석하고 결과를 설명하는 분"]
        posting = dict(duties=[], required=[dict(line=5, parts=lines[4].split()[1:])],
                       preferred=[], additional=[])
        self.assertEqual(conditions.restore_explicit_sections(posting, lines), [2, 3])
        tasks = conditions.split_conditions(posting, lines)
        self.assertEqual(len(tasks), 3)
        self.assertEqual(tasks["L5_1"]["part"], lines[4])

    def test_sales_interest_and_automation(self):
        for phrase in ("구매·영업 등 기업 업무에 관심이 있는 분", "AI를 활용한 영업 업무 자동화"):
            self.assertIsNone(evidence_checks.work_gap(dict(group="required", part=phrase), []))
        task = dict(group="required", part="영업 경력 및 자동화에 관심")
        self.assertIn("영업", evidence_checks.work_gap(task, []))

    def test_asset_scope(self):
        for phrase, scope in (("PC자산관리", "IT 자산 관리"), ("임대차 및 자산 관리", "총무·자산 관리")):
            task = dict(group="duties", part=phrase)
            self.assertIn(scope, evidence_checks.work_gap(task, []))

    def test_revision_boundary(self):
        job = dict(company="회사", role="개발", text="회사\n개발\n지원방법 온라인 접수양식 제출서류\n경력 1년")
        other = dict(job, role="회사 개발", text=job["text"].replace("개발", "회사 개발").replace(
            "접수양식", "접수양식 사람인 이력서 양식"))
        self.assertEqual(job_store.recommendation_text(job), job_store.recommendation_text(other))
        for old, new in (("1년", "2년"), ("개발", "기획"), ("제출서류", "자사 서식 제출서류")):
            changed = dict(job, text=job["text"].replace(old, new))
            self.assertNotEqual(job_store.recommendation_text(job), job_store.recommendation_text(changed))

    @patch("src.analysis.ollama.http.client.HTTPConnection")
    def test_context_retry_only_for_prompt_overflow(self, http):
        def error(message):
            stream = io.BytesIO(json.dumps({"error": message}).encode())
            stream.status = 400
            return stream
        overflow = "the prompt is longer than the context length currently available"
        conn = http.return_value
        conn.getresponse.side_effect = [error(overflow), error(overflow), error("invalid schema")]
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "HTTP 400"):
                ollama.generate("match", {}, {})
        self.assertEqual([json.loads(c.args[2])["options"]["num_ctx"] for c in conn.request.call_args_list],
                         [16384, 24576, 16384])

    @patch("src.analysis.ollama.http.client.HTTPConnection")
    def test_output_retry_bound(self, http):
        def response(reason):
            data = dict(model=ollama.MODEL, response="{}", done_reason=reason, total_duration=1,
                        load_duration=1, prompt_eval_count=1, prompt_eval_duration=1, eval_count=1, eval_duration=1)
            stream = io.BytesIO(json.dumps(data).encode())
            stream.status = 200
            return stream
        conn = http.return_value
        conn.getresponse.side_effect = [response("length"), response("stop"), response("length"), response("length")]
        self.assertTrue(ollama.generate("extract", {}, {})[1]["expanded_retry"])
        with self.assertRaises(ValueError):
            ollama.generate("extract", {}, {})
        self.assertEqual([json.loads(c.args[2])["options"]["num_predict"] for c in conn.request.call_args_list],
                         [4096, 8192, 4096, 8192])
