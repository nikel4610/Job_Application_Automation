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

    def test_no_required_skill_needs_complete_body_and_work_evidence(self):
        self.job["text"] = "가상상사\n데이터 엔지니어\n주요 업무\n데이터 수집·정제\n경력 무관\n학력 무관\n우대사항\nSQL 우대\n근무조건\n정규직"
        self.posting.update(required=[], deadline=0, duties=[dict(line=4, parts=["데이터 수집·정제"])],
                            preferred=[dict(line=8, parts=["SQL"])])
        self.match = {"L4_1": dict(ids=[2], level="확인 필요"), "L8_1": dict(ids=[2], level="충족")}
        self.review.update(decision="보류", levels={k: v["level"] for k, v in self.match.items()})
        project = self.profiles["data_engineer"]["projects"][0]
        self.assertEqual(self.run_case()["prediction"]["decision"], "보류")
        project["text"] = "SQL로 데이터 수집 및 정제 작업 수행"
        result = self.run_case()["prediction"]
        self.assertEqual(result["decision"], "검토 후 지원")
        self.assertEqual(result["levels"]["L4_1"], "확인 필요")
        self.assertIn("데이터 수집·정제", result["entry_review"])
        body = self.job["text"]
        self.job["text"] += "\n지원방법 온라인"
        self.assertEqual(self.run_case()["prediction"]["decision"], "검토 후 지원")
        for text in (body.split("근무조건")[0], body + "\n직무별 자격요건은 상세 링크 참조",
                     body.replace("학력 무관", "자격요건"),
                     body.replace("학력 무관", "자격요건: Python 개발 경험"),
                     body.replace("경력 무관\n학력 무관", "자격요건\nPython 개발 경험")):
            with self.subTest(text=text):
                self.job["text"] = text
                self.assertEqual(self.run_case()["prediction"]["decision"], "보류")

    def test_compare_resume_lines_only_uses_actual_duties(self):
        self.job["text"] += "\n요청 내역 분류\n통계 지표 설계"
        for n in (6, 7):
            self.posting["duties"].append({"line": n, "parts": [self.job["text"].splitlines()[n-1]]})
            self.match[f"L{n}_1"] = {"ids": [], "level": "확인 필요"}
            self.review["levels"][f"L{n}_1"] = "확인 필요"
        self.review["resume_lines"] = {"automation": 6, "data_engineer": 7}
        pred = self.run_case()["prediction"]
        self.assertEqual(pred["resume_basis"], [{"line": 7, "quote": "통계 지표 설계"}])
        self.assertEqual(pred["resume_comparison"]["automation"]["line"], 6)
        for bad in (0, 3, 99, True):
            self.review["resume_lines"]["data_engineer"] = bad
            pred = self.run_case()["prediction"]
            self.assertNotIn("resume_basis", pred)
            self.assertIn("근거가 부족", pred["resume_basis_note"])
            self.assertEqual(pred["recommendation"], app.UNKNOWN)

    def test_compare_duties_no_match_or_only_one_supported(self):
        lines = ["프로그램 검증", "반복 요청 자동화"]
        tasks = {i: dict(line=i, quote=s, group="duties") for i, s in enumerate(lines, 1)}
        result = dict(role="개발자", decision="검토 후 지원")
        versions = {r: {"summary": ["소개"]} for r in app.ROLES}
        answer = dict(automation={"line": 2, "fit": "관련"},
                      data_engineer={"line": 1, "fit": "없음"}, choice="data_engineer")
        app.compare_duties(lambda *args: answer, result, lines, tasks, self.review, versions)
        self.assertEqual(result["recommendation"], "automation")
        self.assertEqual(result["resume_basis"][0]["line"], 2)
        answer["automation"]["fit"] = "직접"
        lines[1] = tasks[2]["quote"] = "영업 문서 작성"
        app.apply_resume(result, lines, tasks, self.review, versions, answer)
        self.assertEqual(result["recommendation"], app.UNKNOWN)
        self.assertNotIn("resume_basis", result)

    def test_submission_notice_is_not_a_job_description(self):
        result = dict(role="공개채용", decision="검토 후 지원")
        tasks = {"a": dict(group="required", quote="정규직", line=1),
                 "b": dict(group="required", quote="포트폴리오 제출 필수", line=2)}
        app.apply_resume(result, ["정규직", "포트폴리오 제출 필수"], tasks, self.review, {})
        self.assertEqual(result["decision"], "보류")
        self.assertEqual(result["recommendation"], app.UNKNOWN)

    def test_keep_wrapped_duty_but_not_next_bullet(self):
        for continuation, expected in [("통한 이슈 해결", [1, 2]), ("ㆍ별도 업무", [1])]:
            lines = ["기술적 원인 분석을", continuation]
            tasks = {i: dict(line=i, quote=s, group="duties") for i, s in enumerate(lines, 1)}
            result = dict(role="개발자", decision="검토 후 지원")
            self.review["resume_lines"] = {"data_engineer": 1}
            app.apply_resume(result, lines, tasks, self.review, app.catalog(self.profiles)[1])
            self.assertEqual([item["line"] for item in result["resume_basis"]], expected)

    def test_no_duty_does_not_use_qualification(self):
        self.review["resume_lines"] = {"automation": 0, "data_engineer": 3}
        pred = self.run_case()["prediction"]
        self.assertFalse(pred["resume_comparison"])
        self.assertIn("저장 본문", pred["resume_basis_note"])

    def test_recover_duties_and_labeled_requirements(self):
        lines = ["주요업무", "[서버 구축, 운영]", "- 서버 설치", "[네트워크]", "- 장애 대응",
                 "자격요건", "필수 요건: 운전면허 보유", "우대 요건: 고객사 대응 경험"]
        posting = dict(required=[], preferred=[], additional=[], duties=[])
        app.restore_explicit_sections(posting, lines)
        self.assertEqual([r["line"] for r in posting["duties"]], [3, 5])
        self.assertEqual(posting["required"][0]["line"], 7)
        self.assertEqual(posting["preferred"][0]["line"], 8)

    def test_recover_plain_text_and_flat_table(self):
        lines = ["주요업무", "사업계획 수립 및 제안서 작성", "업 무 : 에이전트 설계",
                 "담당업무", "테크스택", "우대사항", "인원", "엔지니어", "- 서버 운영"]
        row = {"line": 9, "parts": [lines[-1]]}
        posting = dict(required=[row], preferred=[], additional=[], duties=[row])
        app.restore_explicit_sections(posting, lines)
        self.assertEqual({t["line"] for t in posting["duties"]}, {2, 3, 9})
        self.assertFalse(posting["required"])

    def test_platform_design_with_operations(self):
        versions = {role: {"summary": ["소개"]} for role in app.ROLES}
        tasks = {"a": dict(group="duties", quote="데이터 플랫폼 아키텍처를 설계", line=1),
                 "b": dict(group="duties", quote="장애 진단", line=2)}
        self.assertEqual(app.select_resume("Data Engineer", tasks, versions, "automation"),
                         ("data_engineer", [1]))

    def test_different_domains_never_establish_performed_work(self):
        for duty, unrelated in [
            ("게임기반 미디어아트 구현", "의료영상 모델 연구"),
            ("신규 출시 및 기출시 전 기기 대상", "정책 데이터 파이프라인 개발"),
            ("구매, 계약, 자산관리, 임대차 관리", "공공기관 데이터 연동"),
            ("멀티뷰 3D 복원 파이프라인 고도화", "서비스 DB 적재 파이프라인 운영"),
        ]:
            task = {"group": "duties", "part": duty, "quote": duty}
            with self.subTest(duty=duty):
                self.assertTrue(app.evidence_checks.work_gap(task, [unrelated]))
        task = {"group": "duties", "part": "멀티뷰 3D 복원 파이프라인 고도화"}
        self.assertTrue(app.evidence_checks.work_gap(task, ["멀티뷰 데이터", "서버 개발"]))
        self.assertIsNone(app.evidence_checks.work_gap(task, ["멀티뷰 관절 추론 모델 개발"]))

    def test_comparison_preserves_common_and_distinct_content(self):
        profiles = {r: {"projects": [{"text": "공통 연구"}],
                        "motivation": [{"text": r}], "experience": [{"text": "인턴"}]}
                    for r in app.ROLES}
        payload = app.comparison_profiles(profiles)
        self.assertEqual(payload["common"], {"projects": ["공통 연구"], "experience": ["인턴"]})
        for r in app.ROLES:
            self.assertEqual(payload["differences"][r], {"motivation": [r]})

    def test_semantic_scope_and_specific_motivation(self):
        versions = {"automation": {"motivation": ["의료 영상 연구"]},
                    "data_engineer": {"motivation": ["MRI 영상 전처리 실험"]}}
        self.assertEqual(app.related_work("서버 프로그램의 성능 향상을 위한 최적화 작업", versions), "automation")
        self.assertEqual(app.related_work("고객 업무와 사용자 경험을 면밀히 분석하고 AI로 해결할 과제를 도출", versions), "automation")
        self.assertEqual(app.related_work("의료기기 관련 영상 처리 연구", versions), "data_engineer")
        self.assertIsNone(app.related_work("서버 구성. 영업 절차 최적화", versions))
        self.assertIsNone(app.related_work("의료기기 관련 영상 처리 연구", {}))

    def test_work_in_qualification_stays_out_of_duty_quotes(self):
        lines = ["담당업무", "- 고객 미팅", "경력사항", "- 고객사 및 내부 개발 인력 간",
                 "프로젝트 커뮤니케이션 및 검수 일정 조율 가능자", "근무조건", "- 연봉 협의"]
        p = dict(duties=[dict(line=2, parts=[lines[1]])], required=[], preferred=[], additional=[])
        context = app.work_context(p, lines)
        self.assertEqual(context[4], [4, 5])
        self.assertEqual([t["line"] for t in p["required"]], [4])
        self.assertEqual([t["line"] for t in p["duties"]], [2])

    def test_technology_and_action_must_be_supported(self):
        task = dict(group="duties", part="Python 및 SQL 처리", tool_groups=[["python"], ["sql"]])
        self.assertTrue(app.evidence_checks.work_gap(task, ["Python 처리", "SQL 처리"]))
        self.assertIsNone(app.evidence_checks.work_gap(task, ["Python에서 SQL 처리"]))
        task = dict(group="duties", part="신호 처리 연구", quote="의료기기 영상 처리 및 신호 처리 연구")
        self.assertTrue(app.evidence_checks.work_gap(task, ["MRI 영상 연구"]))
        task["part"] = "의료기기 영상 처리"
        self.assertIsNone(app.evidence_checks.work_gap(task, ["MRI 영상 연구"]))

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

    def test_resume_choice_uses_title_and_real_duties(self):
        versions = {role: {"summary": [role]} for role in app.ROLES}
        for title, work, expected in [
            ("Data Engineer", "품질 검증과 데이터 전처리 자동화", "data_engineer"),
            ("기술지원", "서버 이중화 구축과 장애 처리", "automation"),
            ("엔지니어", "고객사 시스템 유지보수", "automation"),
            ("개발자", "오류 진단 및 성능 개선", "automation"),
        ]:
            rows = {"a": dict(group="duties", quote=work, line=3),
                    "b": dict(group="preferred", quote="데이터 수집과 장애 분석", line=4)}
            for choice in (*app.ROLES, app.UNKNOWN):
                self.assertEqual(app.select_resume(title, rows, versions, choice), (expected, [3]))
        rows["b"]["group"] = "duties"
        self.assertEqual(app.select_resume("개발자", rows, versions, app.UNKNOWN), (app.UNKNOWN, []))
        self.assertEqual(app.select_resume("Data Engineer", {}, versions, "automation"), ("automation", []))

    def test_shared_pipeline_duty_does_not_override_evaluation_role(self):
        versions = {role: {"summary": [role]} for role in app.ROLES}
        rows = {"a": dict(group="duties", quote="AI 모델의 성능 평가", line=4),
                "b": dict(group="duties", quote="데이터 파이프라인 구축", line=5)}
        rows["c"] = rows["b"].copy()
        self.assertEqual(app.select_resume("Agent Evaluation Specialist", rows, versions, "data_engineer"),
                         ("automation", [4]))
        self.assertEqual(app.select_resume("데이터 엔지니어", rows, versions, "automation"),
                         ("data_engineer", [5]))

    def test_role_label_and_raw_choice_are_preserved_separately(self):
        self.job["role"] = "데이터 엔지니어"
        self.job["manual"]["resume"] = "data_engineer"
        self.job["text"] += "\n경력무관(신입포함)\n데이터 정제 및 적재"
        self.posting["role"] = 6
        self.posting["duties"] = [{"line": 7, "parts": ["데이터 정제 및 적재"]}]
        for role in app.ROLES:
            self.profiles[role]["summary"] = [{"text": role, "pages": [1]}]
        self.review["recommendation"] = "automation"
        self.match["L7_1"] = {"ids": [], "level": "확인 필요"}
        self.review["levels"]["L7_1"] = "확인 필요"
        report = self.run_case()
        pred = report["prediction"]
        self.assertEqual(report["raw_extraction"]["role"], 6)
        self.assertEqual(report["raw_review"]["recommendation"], "automation")
        self.assertEqual(pred["role"], "데이터 엔지니어")
        self.assertEqual(pred["recommendation"], "data_engineer")
        self.assertIn("추천 문서: 데이터 엔지니어", pred["reason"])
        self.assertEqual(pred["resume_basis"], [{"line": 7, "quote": "데이터 정제 및 적재"}])
        self.assertTrue(report["comparison"]["same_resume"])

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
        self.assertEqual(result["decision"], "비추천")
        self.assertIn("석사", result["checks"])
        ref, = row["ids"]
        self.assertEqual(report["evidence"]["references"][str(ref)]["text"], "4년제 대학교 졸업")

    def test_required_stack_can_hold_a_positive_review_but_preference_cannot(self):
        self.assertEqual(self.run_case()["prediction"]["decision"], "지원")
        self.job["text"] = self.job["text"].replace("우대: Spark", "필수: C++ 및 Unreal Engine")
        self.posting["preferred"] = []
        self.posting["required"].append({"line": 4, "parts": ["C++ 및 Unreal Engine"]})
        report = self.run_case()
        self.assertEqual(report["prediction"]["decision"], "보류")
        self.assertEqual(report["evidence"]["conditions"]["L4_1"]["missing_required_skill"],
                         [["c++"], ["unreal engine"]])

    def test_optional_experience_embedded_in_qualifications(self):
        self.job["text"] += "\n자격요건\n- Kotlin 개발 경험이 있으면 좋아요."
        self.match["L7_1"] = {"ids": [], "level": "확인 필요"}
        self.review["levels"]["L7_1"] = "확인 필요"
        report = self.run_case()
        self.assertEqual(report["evidence"]["conditions"]["L7_1"]["group"], "preferred")
        self.assertEqual(report["prediction"]["decision"], "지원")

    def test_numbered_requirements_and_unmarked_sentences(self):
        self.job["text"] += "\n필요요건\n1. MongoDB 데이터 모델링\n서버 개발 역량을 갖추신 분입니다.\n우대사항\n1) 분산 처리\n근무조건\n1. 주 5일"
        for key in ["L7_1", "L8_1", "L10_1"]:
            self.match[key] = {"ids": [2], "level": "충족"}
            self.review["levels"][key] = "충족"
        report = self.run_case()
        self.assertEqual(report["restored_lines"], [7, 8, 10])
        rows = report["evidence"]["conditions"]
        self.assertEqual([rows[k]["group"] for k in ("L7_1", "L8_1", "L10_1")],
                         ["required", "required", "preferred"])
        self.assertEqual(report["prediction"]["decision"], "보류")

    def test_mixed_omission_preserves_both_sections(self):
        self.job["text"] += "\n자격요건\n- 학사 이상(석사 우대)"
        for key in ["L7_1", "L7_2"]:
            self.match[key] = {"ids": [], "level": "확인 필요"}
            self.review["levels"][key] = "확인 필요"
        report = self.run_case()
        rows = report["evidence"]["conditions"]
        self.assertEqual(rows["L7_1"]["group"], "required")
        self.assertEqual(rows["L7_2"]["group"], "preferred")

    def test_required_domain_needs_more_than_sql(self):
        self.job["text"] = self.job["text"].replace("우대: Spark", "필수: 기업신용평가 모형 개발 경험")
        self.posting["preferred"] = []
        self.posting["required"].append({"line": 4, "parts": ["기업신용평가 모형 개발 경험"]})
        self.match["L4_1"] = {"ids": [2], "level": "충족"}
        self.review["levels"]["L4_1"] = "충족"
        report = self.run_case()
        self.assertEqual(report["prediction"]["decision"], "보류")
        self.assertEqual(report["prediction"]["levels"]["L4_1"], "확인 필요")
        self.profiles["data_engineer"]["projects"][0]["text"] = "기업신용평가 모형 개발 경험, SQL 쿼리 작성"
        self.assertEqual(self.run_case()["prediction"]["decision"], "지원")

    def test_skipped_bullet_reaches_matching_without_mutating_raw_extraction(self):
        self.job["text"] += "\n자격요건\n- SQL 쿼리 작성\n우대사항\n- 고용형태 : 정규직"
        self.match["L7_1"] = {"ids": [2], "level": "충족"}
        self.review["levels"]["L7_1"] = "충족"
        report = self.run_case()
        self.assertEqual(report["restored_lines"], [7])
        self.assertEqual(len(report["raw_extraction"]["required"]), 1)
        self.assertFalse(report["prediction"]["unassessed"])
        self.assertEqual(report["evidence"]["conditions"]["L7_1"]["group"], "required")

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
