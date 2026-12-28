import unittest
from unittest.mock import Mock

from src import analyze_posting as app
from src.analysis import review_policy as policy


def row(part, group="required", level="충족", **extra):
    return dict(group=group, part=part, final=level, ids=[1], **extra)


class EntryReviewTests(unittest.TestCase):
    def test_recovered_junior_sections_must_be_complete(self):
        lines = ["회사", "개발", "담당업무", "백엔드 개발 및 유지보수", "자격요건",
                 "신입", "학력무관", "근무조건", "정규직"]
        tasks = {"d": row(lines[3], "duties", line=4, related_work="오류 대응")}
        self.assertTrue(app.verified_junior_body(lines, tasks, []))
        for extra in ["경력 2년", "SQL 필수", "개발 경험자", "지원요건", "상세 링크"]:
            self.assertFalse(app.verified_junior_body(lines + [extra], tasks, []))
        self.assertFalse(app.verified_junior_body(lines[:4] + ["추가 업무"] + lines[4:], tasks, []))
        self.assertFalse(app.verified_junior_body(lines, tasks, [dict(group="required", final="미충족")]))

    def test_future_training_does_not_cover_missing_prerequisites(self):
        task = row("서버 및 네트워크 기초 역량을 갖추고 시스템을 습득할 수 있는 분",
                   level="부분 충족", experience_ids=["a"], flags=[], line=1)
        policy.review_capabilities({"t": task}, [], [{"text": "서버 운영"}], {})
        self.assertIn("missing_knowledge", task)
        self.assertNotIn("capability", task)

    def test_graduation_permission_keeps_year_restrictions(self):
        self.tasks.pop("certificate")
        self.tasks["work"] = row("장애 대응", "duties", troubleshooting_refs=[1])
        proof = [dict(group="required", final="충족")]
        self.tasks["year"] = row("27년도 졸업예정 가능", level="확인 필요")
        self.assertEqual(self.decide(education=proof), "검토 후 지원")
        self.tasks["year"]["part"] = "27년도 졸업예정자만 가능"
        self.assertEqual(self.decide(education=proof), "보류")

    def test_resume_signals_require_a_work_action(self):
        versions = {r: {"summary": ["소개"]} for r in app.ROLES}
        for line, expected in [("대규모 데이터 처리 파이프라인", "data_engineer"),
                               ("Kafka 기반 실시간 영상 스트림 처리", "data_engineer"),
                               ("테스트 자동화 체계 구축", "automation")]:
            tasks = {1: dict(line=1, group="duties", quote=line)}
            self.assertEqual(app.select_resume("개발", tasks, versions, "확인 필요"), (expected, [1]))
        for line, expected in [("SQL Tuning 수행", "data_engineer"), ("로그 기반 이슈 추적", "automation"),
                               ("만족도 집계 및 보고서 작성", "data_engineer"),
                               ("AI 도구를 활용해 반복 업무 효율화", "automation"),
                               ("SQL 기초", None), ("로그 확인", None)]:
            self.assertEqual(app.related_work(line, {}), expected)

    def test_document_processing_and_agent_environment(self):
        versions = {role: {"summary": ["소개"]} for role in app.ROLES}
        tasks = {n: dict(line=n, group="duties", quote=q) for n, q in enumerate(
            ["에이전트 평가", "문서 데이터 전처리"], 1)}
        self.assertEqual(app.select_resume("AI 엔지니어", tasks, versions, app.UNKNOWN),
                         ("data_engineer", [2]))
        self.assertEqual(app.related_work("AI 에이전트 개발과 검증 환경 구축", versions), "automation")
        self.assertIsNone(app.related_work("AI 에이전트 개발", versions))

    def setUp(self):
        self.tasks = {
            "degree": row("초대졸 이상"),
            "track": row("경력 무관 (신입 지원 가능)", level="확인 필요"),
            "certificate": row("국가 기사 자격증"),
            "work": row("서버 설치", "duties", "확인 필요", work_gap="근거 부족", work_scope="인프라"),
            "optional": row("운영 경험", "preferred", "확인 필요"),
        }
        self.queue = {policy.REQUIRED: []}

    def decide(self, model="보류", junior=True, tenure=(), education=()):
        return policy.application_opinion(model, self.tasks, tenure, self.queue, education, entry_allowed=junior)

    def test_future_work_does_not_require_previous_employment(self):
        self.assertEqual(self.decide(), "검토 후 지원")
        self.assertEqual(self.tasks["work"]["final"], "확인 필요")
        self.assertEqual(self.decide(junior=False), "보류")
        self.assertEqual(self.decide("비추천"), "비추천")
        self.assertEqual(self.decide(tenure=[dict(exception=False)]), "비추천")
        self.assertEqual(self.decide(education=[dict(group="required", final="미충족")]), "비추천")

    def test_mandatory_or_missing_requirements_are_not_waived(self):
        self.tasks["certificate"]["final"] = "확인 필요"
        self.assertEqual(self.decide(), "보류")
        self.tasks["certificate"]["final"] = "충족"
        self.queue[policy.REQUIRED].append(dict(reasons=["추출 누락"]))
        self.assertEqual(self.decide(), "보류")
        self.queue[policy.REQUIRED].clear()
        self.tasks["experience"] = row("운영 실무 경험 필수", level="확인 필요")
        self.assertEqual(self.decide(), "보류")
        self.tasks["experience"]["missing_required_skill"] = [["SQL"]]
        self.assertEqual(self.decide("지원"), "보류")

    def test_alternative_major_needs_degree_and_relevant_experience(self):
        self.tasks.pop("certificate")
        self.tasks["major"] = row("관련 전공 학사 또는 이에 준하는 경력", level="확인 필요")
        proof = [dict(group="required", final="충족")]
        self.assertEqual(self.decide(education=proof), "보류")
        self.tasks["coding"] = row("Python 개발 경험", experience_ids=["p"])
        self.assertEqual(self.decide(), "보류")
        self.assertEqual(self.decide(education=proof), "검토 후 지원")
        self.assertEqual(self.tasks["major"]["final"], "확인 필요")

    def test_education_and_related_work(self):
        self.tasks.pop("certificate")
        self.assertEqual(self.decide(), "보류")
        self.tasks["work"] = row("실적 정합성 확인", "duties", experience_ids=["a"])
        self.assertEqual(self.decide(), "검토 후 지원")
        self.tasks["course"] = row("IT 교육 이수자", level="확인 필요", training_check=True)
        self.assertEqual(self.decide(), "보류")

    def test_entry_labels(self):
        for text in ("신입", "신입·경력 3~5년", "경력무관(신입포함)", "[신입]"):
            self.assertTrue(policy.entry_allowed([text]))
        for text in ("신입 교육 제공", "경력 무관(신입 제외)", "신입 지원 불가", "급여 (신입 기준 3천만원)"):
            self.assertFalse(policy.entry_allowed([text]))

    def test_documents_are_preparation_not_missing_experience(self):
        text = "포트폴리오 제출 및 실무 면접 발표 모두 필수"
        self.assertTrue(policy.preparation_only(text))
        self.assertEqual(app.submission_review([text], [])["explicit"], [1])
        self.assertFalse(policy.preparation_only("프로젝트 개발 경험 필수 및 포트폴리오 제출"))
        self.assertFalse(policy.preparation_only("포트폴리오를 보유한 분"))
        self.assertEqual(app.submission_review(["포트폴리오 제출 필수 아님"], [])["explicit"], [])
        item = row(text, "additional", "확인 필요", preparation=True)
        policy.triage(item)
        self.assertFalse(item["review_needed"])

    def test_equivalent_ability_keeps_document_and_api_checks(self):
        entries = [{"text": "Python 개발"}, {"text": "공공데이터 API에서 제품 조회"}]
        self.tasks = {
            "dev": row("소프트웨어 개발 경력 1년 이상 또는 이에 준하는 역량", level="확인 필요",
                       experience_ids=["dev"]),
            "skill": row("Python 프로그래밍", experience_ids=["dev"]),
            "api": row("REST API 활용 및 외부 시스템 연동 가능", flags=[], line=1),
            "duty": row("업무 자동화", "duties", experience_ids=["dev"]),
            "portfolio": row("포트폴리오 제출 필수", "additional", "확인 필요", preparation=True),
        }
        selected = {}
        policy.review_capabilities({"api": self.tasks["api"]}, [], entries, selected)
        self.assertEqual(self.tasks["api"]["final"], "부분 충족")
        self.assertEqual(selected, {2: entries[1]})
        self.assertEqual(self.decide(junior=False), "검토 후 지원")
        self.assertEqual(self.decide(junior=False, tenure=[dict(exception=False)]), "비추천")
        self.tasks["api"]["part"] = "REST API 및 백엔드 서비스에 대한 기본적인 이해"
        self.assertEqual(self.decide(junior=False), "보류")
        self.tasks["api"]["part"] = "REST API 활용 및 외부 시스템 연동 가능"
        self.tasks["other"] = row("서버 설계 실무", level="확인 필요")
        self.assertEqual(self.decide(junior=False), "보류")

    def test_personal_check_requires_a_supported_duty(self):
        self.tasks.pop("certificate")
        personal = row("병역 필 또는 면제자로 해외여행에 결격사유가 없는 분", level="확인 필요", flags=[], line=1)
        self.tasks["personal"] = personal
        policy.review_capabilities({"personal": personal}, [], [], {})
        self.assertEqual(self.decide(), "보류")
        self.tasks["work"] = row("장애 분석", "duties", experience_ids=["ops"])
        self.assertEqual(self.decide(), "검토 후 지원")
        self.assertEqual(personal["final"], "확인 필요")
        self.tasks["security"] = row("보안 운영 경험", level="확인 필요")
        self.assertEqual(self.decide(), "보류")

    def test_future_leadership_is_not_past_project_experience(self):
        skill = row("고객사 프로젝트를 주도적으로 이끌어 가실 수 있는 분", level="확인 필요", flags=[], line=1)
        self.tasks["skill"] = skill
        policy.review_capabilities({"skill": skill}, [], [], {})
        self.assertTrue(skill["capability"])
        self.assertEqual(self.decide(), "검토 후 지원")
        self.assertEqual(skill["final"], "확인 필요")
        past = row("고객사 프로젝트를 주도해 본 경험 필수", level="확인 필요", flags=[], line=2)
        policy.review_capabilities({"past": past}, [], [], {})
        self.tasks["past"] = past
        self.assertNotIn("capability", past)
        self.assertEqual(self.decide(), "보류")

    def test_learning_requires_some_evidence_and_does_not_replace_actual_work(self):
        skill = row("서버 기초 지식으로 GPU 기술을 습득해 적용할 수 있는 분", level="부분 충족",
                    experience_ids=["ops"], line=1, flags=[])
        missing = dict(skill, experience_ids=[], flags=[])
        past = dict(skill, part="GPU 기술을 습득하고 적용한 경험 필수", flags=[])
        policy.review_capabilities(dict(skill=skill, missing=missing, past=past), [], [], {})
        self.assertTrue(skill["capability"])
        self.assertNotIn("capability", missing)
        self.assertNotIn("capability", past)

    def test_junior_with_senior_ceiling_needs_related_work(self):
        self.tasks.pop("certificate")
        self.tasks["track"] = row("경력 : 신입 및 경력직 (경력 6년 이하)", level="확인 필요")
        work = row("서버 구축 및 장애 처리", "duties", "확인 필요", experience_ids=["ops"])
        self.tasks["work"] = work
        degree = [dict(group="required", final="충족")]
        self.assertEqual(self.decide(education=degree), "보류")
        policy.review_entry_requirements({"w": work}, [], [{"text": "수집 오류를 분석하고 복구"}], junior=True)
        self.assertEqual(self.decide(education=degree), "검토 후 지원")
        self.assertEqual(work["final"], "확인 필요")
        self.tasks["track"] = row("경력 3년 이상", level="확인 필요")
        self.assertEqual(self.decide(education=degree), "보류")

    def test_explicit_work_history_still_blocks_positive_model_answer(self):
        for part in ("장기 로드맵으로 정리해 실행까지 이끈 경험", "REST API 개발 경험", "설계 패턴 실무 적용 경험"):
            self.tasks["actual"] = row(part, level="유사 경험")
            self.assertEqual(self.decide("지원"), "보류")
        self.tasks["actual"] = row("서비스 구현을 주도할 수 있는 분", level="부분 충족")
        self.assertEqual(self.decide("지원"), "지원")

    def test_junior_ceiling_across_lines(self):
        lines = ["ㆍ경력 : 신입 또는 경력 (6년", "미만)"]
        tasks = {i: row(s, level="확인 필요", line=i, flags=[]) for i, s in enumerate(lines, 1)}
        policy.review_entry_requirements(tasks, lines, [], junior=True)
        self.assertTrue(all(t["junior_track"] for t in tasks.values()))
        self.assertEqual(policy.degree_level("고교졸업 이상"), 0)
        self.assertEqual(policy.degree_level("대학졸업(2,3년)이상"), 1)

    def test_stack_alone_cannot_recommend_an_unqualified_role(self):
        self.tasks = {g: row(g, g, table_column=g) for g in ("duties", "additional", "preferred")}
        self.assertEqual(self.decide(), "보류")
        self.tasks["duties"]["experience_ids"] = ["ops"]
        self.assertEqual(self.decide(), "검토 후 지원")
        self.assertEqual(self.decide(junior=False), "보류")
        self.tasks["exp"] = row("가상화 운영 경력 필수", level="확인 필요")
        self.assertEqual(self.decide(), "보류")

    def test_english_ai_title_needs_automation_duty(self):
        versions = {name: {"summary": ["소개"]} for name in app.ROLES}
        tasks = {"a": dict(line=1, group="duties", quote="반복 업무 자동화"),
                 "b": dict(line=2, group="duties", quote="데이터 전처리")}
        self.assertEqual(app.select_resume("AI Engineer (주니어)", tasks, versions, "data_engineer"),
                         ("automation", [1]))
        tasks.pop("a")
        self.assertFalse(app.select_resume("AI Engineer", tasks, versions, "data_engineer")[1])

    def test_review_input_excludes_resume_choice(self):
        call = Mock(return_value={"decision": "지원"})
        task = dict(group="duties", part="운영", logic=[], ids=[1], level="유사 경험")
        app.review_matches(call, {"role": "개발자"}, {"t": task}, {1: {"text": "경험"}}, True, {"context": []})
        _, payload, schema = call.call_args.args
        self.assertTrue(payload["entry_allowed"])
        self.assertEqual(payload["conditions"]["t"]["group"], "duties")
        self.assertNotIn("versions", payload)
        self.assertEqual(set(schema["properties"]), {"levels", "decision", "reason"})

    def test_section_and_inline_tracks_preserve_common_requirements(self):
        for junior, senior in (("[신입]", "[경력]"), ("신입", "경력")):
            lines = ["자격요건", "공통 기술", junior, "- 학사", senior, "- 실무 5년", "[공통]", "- 영어"]
            self.assertEqual(policy.qualification_tracks(lines), {"신입": {4}, "경력": {6}})
        lines = ["[지원자격]", "- 학사 이상", "- 신입: 프로젝트 경험", "- 경력: 실무 2년", "- 공통 기술"]
        self.assertEqual(policy.qualification_tracks(lines), {"신입": {3}, "경력": {4}})
        for lines in (["자격요건", "경력", "- 실무 2년"], ["급여", "신입: 3000", "경력: 협의"]):
            self.assertFalse(policy.qualification_tracks(lines)["경력"])

    def test_tracks_reach_matching_and_review_independently(self):
        from unittest.mock import patch
        lines = ["회사", "엔지니어", "자격요건", "신입", "- SQL", "경력", "- 개발 경력 5년 이상",
                 "[공통]", "- Python"]
        profiles = {r: {"experience": [{"pages": [1], "text": "Python SQL 개발"}]} for r in app.ROLES}
        reviews = []

        def generate(stage, payload, schema):
            if stage == "extract":
                return dict(company=1, role=2, deadline=0, required=[dict(line=9, parts=["Python"])],
                            duties=[], additional=[], preferred=[], documents=[]), {}
            if stage == "match":
                return {k: dict(ids=[1], level="충족") for k in payload["conditions"]}, {}
            reviews.append((payload["entry_allowed"], set(payload["conditions"])))
            return dict(levels={k: "충족" for k in payload["conditions"]}, reason="자격 검토",
                        decision="지원" if payload["entry_allowed"] else "보류"), {}

        with patch.object(app, "generate", side_effect=generate):
            report = app.analyze_single({"text": "\n".join(lines)}, profiles, None, None)
        self.assertEqual(reviews, [(True, {"L5_1", "L9_1"}), (False, {"L7_1", "L9_1"})])
        self.assertEqual(report["prediction"]["selected_track"], "신입")
        self.assertEqual(report["prediction"]["track_decisions"]["경력"]["decision"], "보류")
        self.assertNotEqual(report["prediction"]["decision"], "보류")
        self.assertEqual(report["prediction"]["recommendation"], app.UNKNOWN)

    def test_career_status_does_not_disqualify_experienced_applicants(self):
        self.tasks["coding"] = row("Python 개발", experience_ids=["project"])
        self.assertEqual(self.decide("비추천", junior=False), "보류")
        self.assertEqual(self.decide("비추천", junior=False, tenure=[dict(exception=False)]), "비추천")

    def test_major_list_preserves_other_requirements(self):
        from src.analysis import evidence_checks
        part = "컴퓨터공학, 산업공학 등 관련 전공"
        self.assertIsNone(evidence_checks.specific_work(part, [], education=["산업공학과 졸업"]))
        self.assertIsNotNone(evidence_checks.specific_work(part, [], education=["경영학과 졸업"]))
        self.assertIsNotNone(evidence_checks.specific_work(part + " 및 실제 운전 가능자", [],
                                                           education=["산업공학과 졸업"]))

    def test_shared_requirements_and_degree_boundaries(self):
        entries = [{"text": "학사 졸업", "sources": [{"section": "education"}]}]
        lines = ["지원자격", "신입 : 석사 이상 연구원 (관련 기술 우대)", "경력 : 관련 개발 2년 이상"]
        self.assertEqual(policy.education_checks(lines, entries)[0]["final"], "미충족")
        self.assertEqual(policy.education_checks(["신입 : 석사 이상 우대"], entries), [])
        self.assertEqual(policy.education_checks(["신입 : 석사 이상 또는 동등한 경력"], entries), [])

    def test_prospective_tasks_are_not_sales_experience(self):
        from src.analysis import evidence_checks
        task = row("개발 문서화 및 파트너사 기술 협업 지원", "duties")
        self.assertIsNone(evidence_checks.work_gap(task, []))
        task["part"] = "파트너사 영업 실무"
        self.assertIn("영업", evidence_checks.work_gap(task, []))

    def test_unrelated_lines_cannot_waive_missing_skill(self):
        self.tasks.pop("certificate")
        self.tasks["work"] = row("오류 분석", "duties", experience_ids=["ops"])
        self.tasks["skill"] = row("개발 기초 지식", level="확인 필요",
                                    missing_required_skill=[["tool"]], related_lines=[2])
        self.assertEqual(self.decide(), "보류")
        self.assertEqual(self.tasks["skill"]["final"], "확인 필요")
        self.tasks["skill"].pop("related_lines")
        self.assertEqual(self.decide(), "보류")

    def test_degree_alone_does_not_satisfy_project_requirement(self):
        degree = [dict(group="required", final="충족")]
        self.tasks["research"] = row("신입: 학사 또는 석사 및 관련 분야 프로젝트", level="확인 필요",
                                     review_level="충족")
        self.assertEqual(self.decide(education=degree), "보류")
