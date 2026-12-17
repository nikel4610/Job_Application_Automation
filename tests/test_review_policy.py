import hashlib
import unittest

from src import review_policy as policy


def entry(text, project):
    return {"text": text, "spans": [{"experience": project, "start": 0, "end": len(text)}]}


def condition(part, group="required", ids=(1, 2)):
    return dict(part=part, ids=list(ids), group=group, line=1, flags=[], final="충족",
                level="충족", review_level="충족")


class ReviewTests(unittest.TestCase):
    def test_two_projects_cannot_prove_one_workflow(self):
        task = condition("API로 시스템을 연결하고 오류 분석")
        entries = [entry("배송 API 호출", "shop"), entry("장애 추적", "portal")]
        policy.check_context(task, entries)
        policy.triage(task)
        self.assertEqual(task["final"], "부분 충족")
        self.assertEqual(task["priority"], policy.REQUIRED)
        self.assertEqual(task["supporting_experiences"], [])

    def test_same_project_multiple_pages(self):
        task = condition("API로 시스템을 연결하고 오류 분석")
        policy.check_context(task, [entry("배송 API 호출", "shop"), entry("장애 추적", "shop")])
        policy.triage(task)
        self.assertEqual(task["supporting_experiences"], ["shop"])
        self.assertEqual(task["priority"], policy.CLEAR)

    def test_mixed_paragraph_split(self):
        text = "결제 API 연동. 알림 오류 복구."
        key = hashlib.sha256(text.encode()).hexdigest()
        pos = text.index("알림")
        rows = [{"text": text}]
        policy.attach_spans(rows, {key: [dict(start=0, end=pos, experience="billing"),
                                         dict(start=pos, end=len(text), experience="alerts")]})
        task = condition("API 연동 및 오류 대응", ids=[1])
        policy.check_context(task, rows)
        self.assertEqual(task["final"], "부분 충족")

    def test_stale_mapping(self):
        with self.assertRaises(ValueError):
            policy.attach_spans([{"text": "changed"}], {})

    def test_independent_skills_and_one_workflow(self):
        self.assertFalse(policy.linked_actions("Python과 SQL 사용 경험"))
        for part, first, second in [("AWS 환경에서 모델 배포", "AWS 운영", "로컬 모델 배포"),
                                    ("Python으로 API 연동", "Python 작성", "Java로 API 연동"),
                                    ("도구를 구축하고 운영", "도구 구축", "서버 운영")]:
            task = condition(part)
            policy.check_context(task, [entry(first, "A"), entry(second, "B")])
            self.assertEqual(task["final"], "부분 충족")

    def test_priority_dedup_and_unassessed(self):
        tasks = {"one": condition("Python"), "two": condition("SQL")}
        for task in tasks.values():
            task["flags"].append("근거 없음")
            task["final"] = "확인 필요"
        q = policy.summarize(tasks, [dict(line=2, group="preferred")],
                             dict(explicit=[3], needs_review=[]), [], ["필수", "우대", "제출"])
        self.assertEqual([row["line"] for row in q[policy.REQUIRED]], [1, 3])
        self.assertEqual([row["line"] for row in q[policy.INFO]], [2])

    def test_conflict_and_audit_are_distinct(self):
        task = condition("SQL")
        task["flags"] = ["기술 일치 후보 보완", "복수 출처의 수행 범위 대조"]
        policy.triage(task)
        self.assertFalse(task["review_needed"])
        task["level"] = "부분 충족"
        policy.triage(task)
        self.assertTrue(task["review_needed"])

    def test_tenure_is_only_an_upper_bound(self):
        rows = [{"text": "총 경력 2년 3개월", "sources": [{"section": "total_experience"}]}]
        results = policy.seniority(["관련 경력 7년 이상", "관련 경력 3년 이상 또는 이에 준하는 역량",
                                    "경력 1년 이상", "경력 4년 이상 우대"], rows)
        self.assertEqual([r["exception"] for r in results], [False, True])
    def test_service_error_is_not_a_word_fragment(self):
        task = condition("API 연동 후 오류 원인 분석")
        policy.check_context(task, [entry("날씨 앱에서 API 호출", "app"),
                                    entry("수집 오류 분석", "pipeline")])
        self.assertEqual(task["action_evidence"], {"app": ["외부 연동"], "pipeline": ["장애 분석"]})
        self.assertEqual(task["final"], "부분 충족")

    def test_allow_equivalent_experience_and_dedupe(self):
        rows = [{"text": "총 경력 2년", "sources": [{"section": "total_experience"}]}]
        checks = policy.seniority(["경력", "5년 ↑", "웹 개발 경력 5년 이상 또는 이에 준하는 역량",
                                   "우대사항", "관련 경력 7년 이상"], rows)
        self.assertEqual(len(checks), 1)
        self.assertTrue(checks[0]["exception"])
        check = policy.seniority(["분석 또는 웹 개발 경력 5년 이상"], rows)
        self.assertFalse(check[0]["exception"])

    def test_unsupported_named_tools_are_not_hidden(self):
        task = condition("Unix 또는 Linux 운영")
        policy.check_context(task, [entry("배치 작성", "ops"), entry("시스템 운영", "ops")])
        policy.triage(task)
        self.assertEqual(task["priority"], policy.REQUIRED)

    def test_independent_preference_does_not_interrupt(self):
        task = condition("원격 협업", group="preferred")
        task["final"] = "부분 충족"
        policy.triage(task)
        self.assertEqual(task["priority"], policy.INFO)
        self.assertFalse(task["review_needed"])

    def test_insufficient_evidence_holds_positive_decision(self):
        task = condition("데이터 가공")
        task["final"] = "확인 필요"
        queue = {policy.REQUIRED: ["근거 확인"]}
        self.assertEqual(policy.application_opinion("지원", {"A": task}, [], queue), "보류")
        self.assertEqual(policy.application_opinion("비추천", {"A": task}, [], queue), "비추천")

    def test_later_documents_are_not_application_blockers(self):
        q = policy.summarize({}, [], dict(explicit=[], needs_review=[2]), [],
                             ["최종 채용 시", "성적증명서"])
        self.assertFalse(q[policy.REQUIRED])
        self.assertEqual(q[policy.INFO][0]["line"], 2)


    def test_integration_erasure(self):
        for first, expected in [("회원 API 호출", "충족"), ("회원 목록 정리", "확인 필요")]:
            task = condition("워크플로우 도구 또는 API 연동")
            policy.check_context(task, [entry(first, "shop"), entry("문서 자동화", "editor")])
            self.assertEqual(task["final"], expected)

    def test_generic_api_not_llm_api(self):
        task = condition("LLM API 활용")
        policy.check_context(task, [entry("날씨 API 조회", "shop"), entry("LLM 평가", "other")])
        self.assertEqual(task["final"], "부분 충족")

    def test_alternative_before_year_does_not_waive_minimum(self):
        rows = [{"text": "경력 총 1년", "sources": [{"section":"total_experience"}]}]
        self.assertFalse(policy.seniority(["개발 또는 설계 경력 5년 이상"], rows)[0]["exception"])

    def test_tool_and_work_must_share_project(self):
        cases = [
            ("수업, 프로젝트 등에서 Excel이나 Google Sheets로 결과 정리",
             "Google Sheets 활용", "결과 정리"),
            ("리눅스 셸 또는 cron으로 배치 개발 또는 운영 경험", "리눅스 셸 사용", "배치 운영"),
            ("AI를 활용해 디자인 완성도 높은 웹사이트·앱 구현", "AI 활용", "웹 디자인 구현"),
        ]
        for part, tool, work in cases:
            for project in ("other", "same"):
                with self.subTest(part=part, project=project):
                    task = condition(part)
                    policy.check_context(task, [entry(tool, "same"), entry(work, project)])
                    self.assertEqual(task["final"] == "충족", project == "same")

    def test_tool_scope_and_alternatives(self):
        for part, evidence, full in [
            ("Excel로 결과 정리", "Google Sheets로 결과 정리", False),
            ("Excel 또는 Google Sheets로 결과 정리", "엑셀로 결과 정리", True),
            ("Excel 등으로 결과 정리", "다른 도구로 결과 정리", True),
            ("Linux shell 및 cron 배치 운영", "Linux cron 배치 운영", False),
            ("리눅스 셸 또는 cron으로 배치 개발 또는 운영 경험", "Linux 서버 운영", False),
            ("리눅스 셸 또는 cron으로 배치 개발 또는 운영 경험", "Linux cron 배치 개발", True),
            ("AI 활용 웹 디자인 구현", "AI 에이전트 자료 이전", False),
            ("AI 활용 웹 디자인 구현", "ChatGPT로 웹 UI 구현", True),
            ("워크플로우 도구 또는 API 연동", "n8n 워크플로우 자동화", True),
        ]:
            with self.subTest(part=part, evidence=evidence):
                task = condition(part, ids=(1,))
                policy.check_context(task, [entry(evidence, "p")])
                self.assertEqual(task["final"] == "충족", full)

    def test_isolated_mentions_do_not_establish_partial_use(self):
        for part, evidence in [
            ("리눅스 셸 또는 cron으로 배치 개발 또는 운영", "데이터 수집 서비스 운영"),
            ("AI 활용 웹 디자인 구현", "AI 에이전트로 파일 이동 구현"),
            ("Excel로 결과 정리", "데이터 정리"),
        ]:
            task = condition(part, ids=(1,))
            policy.check_context(task, [entry(evidence, "p")])
            policy.triage(task)
            self.assertEqual(task["final"], "확인 필요")
            self.assertEqual(task["priority"], policy.REQUIRED)
