import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import analyze_posting as app


class PostingTests(unittest.TestCase):
    def setUp(self):
        self.job = {"text": "가상상사\n데이터 엔지니어\n필수: SQL\n우대: Spark\n상시 채용",
                    "manual": {"decision": "지원 의향 있음", "reason": "비공개판단",
                               "resume": "automation"},
                    "reference": {"required": [3], "preferred": [4]}}
        self.profiles = {"automation": {"skills": [{"pages": [1], "text": "문서 편집"}]},
                         "data_engineer": {"projects": [{"pages": [2], "text": "SQL 쿼리 작성"}]}}
        self.posting = {"company": 1, "role": 2, "deadline": 5,
                        "required": [{"line": 3, "parts": ["SQL"]}],
                        "preferred": [{"line": 4, "parts": ["Spark"]}],
                        "additional": [], "duties": [], "documents": []}
        self.match = {"L3_1": {"ids": [2], "level": "충족"}, "L4_1": {"ids": [], "level": "확인 필요"}}
        self.review = {"levels": {"L3_1": "충족", "L4_1": "확인 필요"}, "decision": "지원",
                       "recommendation": "data_engineer", "reason": "SQL", "checks": ["Spark"]}

    def run_case(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
                app, "generate", side_effect=[(x, {}) for x in (self.posting, self.match, self.review)]) as model:
            path = app.analyze(self.job, self.profiles, Path(folder))
            self.assertEqual([c.args[0] for c in model.call_args_list], ["extract", "match", "review"])
            reason = model.call_args_list[-1].args[2]["properties"]["reason"]
            self.assertEqual(reason, {"type": "string", "minLength": 1, "maxLength": 160})
            for call in model.call_args_list:
                payload = call.args[1]
                self.assertNotIn("비공개판단", str(payload))
                self.assertNotIn("manual", payload)
                self.assertNotIn("reference", payload)
            self.assertEqual(list(model.call_args_list[0].args[1]), ["posting"])
            return json.loads(path.read_text(encoding="utf-8"))

    def test_source_review_before_generation(self):
        with patch.object(app, "generate") as model:
            for detail, reason in [
                ("담당업무\n운영\n지원자격\n경력\n- 관련 경력\n주요업무\n개발\n자격요건\n신입", "review_roles"),
                ("직종 선택 : 개발 > 서버\n선택 : 개발 > 운영\n근무지 주소 서울", "manual_body_required"),
            ]:
                with self.assertRaisesRegex(ValueError, reason):
                    app.analyze({"text": "회사\n채용\n"+detail}, self.profiles, Path("."))
            model.assert_not_called()
        self.assertIsNone(app.source_issue(["회사", "안전 부문 채용", "위험성 평가"]))
        self.assertIsNone(app.source_issue(["회사", "직무", "주요업무", "담당업무", "자격요건", "지원자격"]))
        self.assertIsNone(app.source_issue(["회사", "직무", "담당업무", "개발", "직종 선택 : 개발 > 서버"]))

    def test_cli_profile_selection_and_saved_versions(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "DATA", Path(folder)):
            def write(name, obj):
                path = app.DATA / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(obj), encoding="utf8")

            write("postings/1.json", self.job)
            write("profiles/resumes.json", self.profiles)
            (app.DATA / "resumes").mkdir()
            pdf = {}
            for role in app.ROLES:
                raw = role.encode()
                (app.DATA / "resumes" / f"{role}.pdf").write_bytes(raw)
                pdf[role] = {"sha256": hashlib.sha256(raw).hexdigest()}
            write("selection.json", pdf)
            self.profiles["automation"]["education"] = [{"pages": [2], "text": "학사 졸업"}]
            mapping = {hashlib.sha256(e["text"].encode()).hexdigest(): []
                       for e in app.catalog(self.profiles)[0]}
            write("profile-v2/profile.json", {"pdf": pdf, "profiles": self.profiles, "experience_map": mapping})
            hashes = {}
            for args, kind in [([], "extended"), (["--profile-v2"], "extended"),
                               (["--profile", "basic"], "basic")]:
                with self.subTest(args=args), patch.object(
                        app, "generate", side_effect=[(v, {}) for v in (self.posting, self.match, self.review)]) as model:
                    path = app.main(["1", *args])
                    info = json.loads(path.read_text(encoding="utf8"))["profile"]
                    self.assertEqual(info["kind"], kind)
                    self.assertEqual(info["resume_sha256"], {k: v["sha256"] for k, v in pdf.items()})
                    evidence = model.call_args_list[1].args[1]["evidence"]
                    self.assertEqual("학사 졸업" in evidence.values(), kind == "extended")
                    self.assertEqual(hashes.setdefault(kind, info["input_sha256"]), info["input_sha256"])
            self.assertNotEqual(hashes["basic"], hashes["extended"])
            (app.DATA / "resumes/automation.pdf").write_bytes(b"changed")
            for kind in hashes:
                with self.assertRaisesRegex(ValueError, "automation.pdf"):
                    app.load_profile(kind)

    def test_saved_evidence_and_independent_prediction(self):
        report = self.run_case()
        self.assertEqual(report["prediction"]["deadline"], "상시 채용")
        self.assertFalse(report["comparison"]["same_resume"])
        self.assertEqual(report["evidence"]["references"]["2"]["sources"][0]["pages"], [2])
        self.assertEqual(report["source"], self.job)
        self.assertEqual(len(report["stages"]), 3)

    def test_education_reaches_saved_decision_and_evidence(self):
        self.job["text"] += "\n학력\n석사\n이상"
        self.profiles["automation"]["education"] = [{"text": "4년제 대학교 졸업", "pages": [2]}]
        report = self.run_case()
        result = report["prediction"]
        row, = result["education_checks"]
        self.assertEqual(row["final"], "미충족")
        self.assertEqual(result["decision"], "검토 후 지원")
        self.assertIn("석사", result["checks"])
        ref, = row["ids"]
        self.assertEqual(report["evidence"]["references"][str(ref)]["text"], "4년제 대학교 졸업")

    def test_unsupported_search_work_blocks_unconditional_support(self):
        self.job["text"] = self.job["text"].replace("SQL", "RAG 검색 성능 개선")
        self.posting["required"][0]["parts"] = ["RAG 검색 성능 개선"]
        self.profiles["data_engineer"]["projects"][0]["text"] = "생성 결과 검수"
        result = self.run_case()["prediction"]
        self.assertEqual(result["levels"]["L3_1"], "확인 필요")
        self.assertEqual(result["decision"], "보류")
        self.assertIn("필수: RAG 검색 성능 개선", result["checks"])

    def test_bad_reference(self):
        for ref in (-1, 3, False):
            self.match["L3_1"]["ids"] = [ref]
            with self.assertRaises(ValueError):
                self.run_case()

    def test_invalid_line(self):
        for number in (0, 4, 6):
            self.posting["required"][0]["line"] = number
            with self.assertRaises(ValueError):
                self.run_case()

    def test_missing_condition(self):
        self.posting["preferred"] = []
        del self.match["L4_1"], self.review["levels"]["L4_1"]
        self.assertEqual(self.run_case()["comparison"]["preferred"]["missing"], [4])

    def test_invented_date(self):
        self.posting["deadline"] = "2099-12-31"
        with self.assertRaises(ValueError):
            self.run_case()

    def test_without_manual(self):
        del self.job["manual"]
        self.assertNotIn("same_resume", self.run_case()["comparison"])

    def test_common_experience(self):
        self.profiles["automation"]["projects"] = [{"text": "SQL 쿼리 작성", "pages": [5]}]
        entries, _ = app.catalog(self.profiles)
        self.assertEqual(len(entries), 2)
        self.assertEqual([row["pages"] for row in entries[1]["sources"]], [[5], [2]])

    def test_split_requirement_and_recheck(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "SQL, 다른 분야")
        self.posting["required"][0]["parts"].append("다른 분야")
        self.match["L3_2"] = {"ids": [2], "level": "충족"}
        self.review["levels"]["L3_2"] = "유사 경험"
        self.review["levels"]["L4_1"] = "충족"
        rows = self.run_case()["evidence"]["conditions"]
        self.assertEqual(rows["L3_2"]["final"], "유사 경험")
        self.assertTrue(rows["L3_2"]["review_needed"])
        self.assertEqual(rows["L4_1"]["final"], app.UNKNOWN)

    def test_missing_review(self):
        del self.review["levels"]["L4_1"]
        with self.assertRaises(ValueError):
            self.run_case()

    def test_document_omission_and_exceptions(self):
        self.job["text"] += "\n포트폴리오 (필수 제출)\n예시: 사이트\n필수 제출 아님\n사전 인터뷰"
        self.job["reference"]["documents"] = [6]
        self.posting["documents"] = [7]
        result = self.run_case()
        self.assertEqual(result["comparison"]["model_documents_missing"], [6])
        self.assertEqual(result["evidence"]["submission"]["explicit"], [6])
        self.assertEqual(result["evidence"]["submission"]["needs_review"], [7])
        self.assertIn("9", result["evidence"]["submission"]["context"])

    def test_cross_line_drift(self):
        self.posting["required"][0]["parts"] = ["Spark"]
        report = self.run_case()
        self.assertEqual(report["prediction"]["required"][0]["parts"], ["필수: SQL"])
        self.assertEqual(report["raw_extraction"]["required"][0]["parts"], ["Spark"])

    def test_other_industry_not_full_match(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "제조업 SQL 분석")
        row = self.run_case()["evidence"]["conditions"]["L3_1"]
        self.assertEqual(row["final"], "부분 충족")
        self.assertIn("제조업", row["missing_terms"])

    def test_unrelated_evidence(self):
        self.match["L4_1"] = {"ids": [1], "level": "충족"}
        self.review["levels"]["L4_1"] = "충족"
        self.assertEqual(self.run_case()["prediction"]["levels"]["L4_1"], app.UNKNOWN)

    def test_any_one_skill(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "Python, SQL 중 1개 이상")
        self.assertEqual(self.run_case()["prediction"]["levels"]["L3_1"], "충족")

    def test_only_generic_words(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "유통 데이터 관리")
        self.profiles["data_engineer"]["projects"][0]["text"] = "공공 데이터 정제"
        self.assertEqual(self.run_case()["prediction"]["levels"]["L3_1"], app.UNKNOWN)

    def test_grouped_skills(self):
        self.posting["additional"] = [{"line": 6, "parts": ["엑셀, 문서작성"]}]
        tasks = app.split_conditions(self.posting, self.job["text"].splitlines() + ["기술: 엑셀, 문서작성"])
        self.assertEqual([tasks[k]["part"] for k in ("L6_1", "L6_2")], ["엑셀", "문서작성"])

    def test_different_partner(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "디자이너와 협업")
        self.profiles["data_engineer"]["projects"][0]["text"] = "회계팀과 협업"
        self.assertEqual(self.run_case()["prediction"]["levels"]["L3_1"], "유사 경험")

    def test_unverified_claim_is_separate(self):
        self.review["reason"] = "가상도구로 자동 복구 구현"
        result = self.run_case()
        self.assertEqual(result["raw_review"]["reason"], self.review["reason"])
        self.assertNotIn("자동 복구", result["prediction"]["reason"])

    def test_not_split_short_duty(self):
        self.posting["duties"] = [{"line": 6, "parts": ["운영 및 개선"]}]
        tasks = app.split_conditions(self.posting, self.job["text"].splitlines() + ["운영 및 개선"])
        self.assertEqual(tasks["L6_1"]["part"], "운영 및 개선")

    def test_attachment_heading_and_optional_exception(self):
        lines = ["*필수첨부*", "- 신청서", "- 약력", "- 작업물(선택)", "접수기간", "- 설명"]
        self.assertEqual(app.submission_review(lines, [2, 3])["explicit"], [2, 3])

    def test_omitted_eligibility_is_not_silently_inferred(self):
        lines = ["▪ 지원 자격", "- 학력", "- 출장 가능", "근무조건", "- 주 5일"]
        self.posting["required"][0]["line"] = 2
        rows = app.check_sections(self.posting, lines)
        self.assertEqual(rows, [{"line": 3, "group": "required", "quote": "- 출장 가능",
                                 "final": "확인 필요"}])

    def test_technology_boundaries(self):
        self.assertFalse(app.contains_term("ml", "HTML과 XML"))
        self.assertTrue(app.contains_term("ml", "ML/DL 모델"))
        self.assertTrue(app.contains_term("sql", "SQL을 이용"))

    def test_no_overlap_for_industry_options(self):
        task = {"part": "농업 또는 운송", "missing_terms": ["농업", "운송"]}
        self.assertEqual(app.assess(task, "병원", "유사 경험"), app.UNKNOWN)

    def test_or_uses_shared_action(self):
        task = {"part": "JAX 또는 PyTorch 기반 DL 모델 개발"}
        self.assertIn("OR", app.requirement(task["part"])["logic"])
        self.assertEqual(app.assess(task, "PyTorch로 딥러닝 모델 학습", "충족"), "충족")
        self.assertTrue(app.contains_term("dl", "딥러닝"))
        self.assertTrue(app.contains_term("파이썬", "Python으로 개발"))

    def test_all_required(self):
        self.assertEqual(app.assess({"part": "Python 및 SQL"}, "Python", "충족"), "부분 충족")
        self.assertEqual(app.assess({"part": "Python 및 SQL"}, "Python과 SQL", "충족"), "충족")

    def test_example_not_required(self):
        task = {"part": "Power BI 등 시각화 도구 활용"}
        self.assertIn("EXAMPLE", app.requirement(task["part"])["logic"])
        self.assertEqual(app.assess(task, "Tableau 시각화 보고서 제작", "충족"), "충족")

    def test_duration_without_adding_roles(self):
        text = "경력 총 1년 4개월"
        self.assertEqual(app.assess({"part": "총 경력 1년 이상 2년 이하"}, text, "충족"), "충족")
        for part in ("총 경력 2년 이상", "관련 분야 경력 1년 이상"):
            self.assertEqual(app.assess({"part": part}, text, "충족"), app.UNKNOWN)

    def test_separate_provenance_and_review(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "SQL 및 문서 편집")
        self.match["L3_1"]["ids"] = [1, 2, 2]
        report = self.run_case()
        row = report["evidence"]["conditions"]["L3_1"]
        self.assertEqual(row["ids"], [1, 2])
        self.assertEqual(row["final"], "충족")
        self.assertFalse(row["review_needed"])
        self.assertIn("복수 출처의 수행 범위 대조", row["flags"])
        self.assertEqual(row["priority"], "확인 완료")
        self.assertEqual(len(report["evidence"]["references"]), 2)

    def test_manual_recovery_does_not_prove_automation(self):
        self.assertEqual(app.assess({"part": "자동 복구"}, "오류 직접 복구", "충족"), app.UNKNOWN)

    def test_diploma_requires_evidence(self):
        self.assertEqual(app.assess({"part": "대학 졸업"}, "교육 이수", "충족"), app.UNKNOWN)

    def test_reject_excess_refs(self):
        self.match["L3_1"]["ids"] = [1, 2, 2, 1]
        with self.assertRaises(ValueError):
            self.run_case()

    def test_db_design_requires_more_than_loading(self):
        self.assertEqual(app.assess({"part": "DB 설계 및 적재"},
                                    "DB 적재\n작업 지침 설계", "충족"), "부분 충족")

    def test_evaluation_does_not_prove_deployment(self):
        self.assertEqual(app.assess({"part": "LLM 구축 및 운영"},
                                    "Ollama로 LLM 출력 비교", "충족"), "부분 충족")

    def test_skill_name_only_is_not_delivery(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "SQL 실무 활용")
        self.profiles["data_engineer"] = {"skills": [{"text": "SQL", "pages": [2]}]}
        row = self.run_case()["evidence"]["conditions"]["L3_1"]
        self.assertEqual(row["final"], app.UNKNOWN)

    def test_direct_project_over_generic_link(self):
        entries = [{"text": "서비스 연동", "sources": [{"section": "summary"}]},
                   {"text": "도서 API 호출", "sources": [{"section": "projects"}]}]
        refs = app.grounded_refs({"part": "워크플로우 또는 외부 API"}, [1], entries)
        self.assertEqual(refs, [2, 1])

    def test_certificate_not_interchangeable(self):
        task = {"part": "전기기사"}
        self.assertEqual(app.assess(task, "다른기사 자격증", "충족"), app.UNKNOWN)

    def test_same_summary_different_projects(self):
        task = {"part": "LLM 구축 및 운영"}
        self.assertEqual(app.assess(task, "사이트 운영. - LLM 결과 검수", "충족"), "부분 충족")
        self.assertEqual(app.assess({"part": task["part"]}, "LLM 서버 구축과 운영", "충족"), "충족")

    def test_no_restrictions_not_skipped(self):
        lines = ["자격요건", "• 경력 무관", "• 학력무관"]
        self.assertEqual(app.check_sections(self.posting, lines), [])

    def test_duration_alone_does_not_imply_relevant_experience(self):
        self.job["text"] = self.job["text"].replace("필수: SQL", "해당직무 근무경험")
        self.profiles["data_engineer"] = {"total_experience": [{"text": "경력 총 1년", "pages": [1]}]}
        self.assertEqual(self.run_case()["prediction"]["levels"]["L3_1"], app.UNKNOWN)
