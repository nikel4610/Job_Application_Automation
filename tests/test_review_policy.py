import hashlib
import unittest

from src.analysis import review_policy as policy


def entry(text, project):
    return {"text": text, "spans": [{"experience": project, "start": 0, "end": len(text)}]}


def condition(part, group="required", ids=(1, 2)):
    return dict(part=part, ids=list(ids), group=group, line=1, flags=[], final="충족",
                level="충족", review_level="충족")


class ReviewTests(unittest.TestCase):
    def test_product_build_and_release_are_not_tool_setup(self):
        for part, direct in [
            ("AI 에이전트로 작동하는 제품을 만들어 본 경험", "AI 에이전트로 고객 제품 개발"),
            ("소프트웨어를 직접 만들고 출시해 본 경험", "소프트웨어 직접 개발 및 출시")]:
            for evidence, ok in [("AI 에이전트 지침 설계 및 설치", False), (direct, True)]:
                task = condition(part, ids=(1,))
                policy.check_context(task, [entry(evidence, "a")])
                self.assertEqual(task["final"] == "충족", ok)

    def test_interest_is_personal_but_not_a_skill_waiver(self):
        for text, ok in [("지도 분야에 관심이 있으신 분", True),
                         ("지도 개발 경험이 있고 지도 분야에 관심이 있으신 분", False)]:
            t = condition(text, ids=())
            policy.review_capabilities({"q": t}, [], [], {})
            self.assertEqual(bool(t.get("personal_check")), ok)

    def test_entry_with_supported_preference_and_degree(self):
        required = [condition("신입 / 경력 3년 이상"), condition("대학교졸업(4년)이상")]
        required[0]["final"] = "확인 필요"
        tasks = {"d":condition("인프라 제안", "duties"), "p":condition("자격증: 국가기술기사", "preferred")}
        tasks["d"]["final"] = "확인 필요"
        tasks["p"]["verified_certificate"] = True
        degree = [dict(group="required", final="충족")]
        for extra, expected in [([],True), ([dict(condition("Linux 구축 경험"), final="확인 필요")],False)]:
            self.assertEqual(policy.entry_review_supported(required+extra, tasks, degree, {policy.REQUIRED:[]}), expected)

    def test_unspecified_language_proficiency(self):
        task = condition("ㆍ언어 개발 능숙한자", ids=(1,))
        policy.check_context(task, [entry("Python 데이터 수집", "data")])
        self.assertEqual(task["final"], "확인 필요")

    def test_ai_tool_interest_requires_usage_evidence(self):
        row = condition("AI 서비스를 적극적으로 활용하고 새로운 기술에 관심이 많은 분", ids=())
        row["final"] = "확인 필요"
        policy.review_capabilities({"a": row}, [], [], {})
        self.assertFalse(row.get("personal_check"))
        example = dict(entry("Codex를 활용해 작업 지침 설계", "p"), sources=[{"section":"projects"}])
        policy.review_capabilities({"a": row}, [], [example], {})
        self.assertEqual((row["ids"], row["final"], row["personal_check"]), ([1], "부분 충족", True))

    def test_direct_ownership_and_model_changes_need_actual_work(self):
        cases = [
            ("오픈소스 모델을 직접 수정하고 학습한 경험", "수집 코드 수정, 모델 학습",
             "오픈소스 모델 수정 후 모델 학습"),
            ("업무 프로세스 개선을 이끌어 본 경험", "업무 자동화 참여", "업무 프로세스 개선 주도"),
        ]
        for part, indirect, direct in cases:
            for text in (indirect, direct):
                task = condition(part, ids=(1,))
                policy.check_context(task, [entry(text, "a")])
                self.assertEqual(task["final"] == "충족", text == direct, task)
                decision = policy.application_opinion("지원", {"t": task}, [], {policy.REQUIRED: []})
                self.assertEqual(decision, "지원" if text == direct else "보류")

    def test_major_is_checked_against_education(self):
        items = [dict(entry("등록 시스템 운영", "a"), sources=[dict(section="experience")]),
                 dict(entry("기계공학과 졸업", "b"), sources=[dict(section="education")])]
        for part, level in [("컴퓨터공학과 전공", "확인 필요"), ("공학계열 전공자", "충족")]:
            task = condition(part, ids=(1,))
            selected = {}
            policy.check_major(task, items, selected)
            self.assertEqual((task["ids"], task["final"], list(selected)), ([2], level, [2]))
        task = condition("관련 학과 또는 개발 경험", ids=(1,))
        policy.check_major(task, items, {})
        self.assertEqual(task["ids"], [1])

    def test_transferable_operations_requires_same_project(self):
        task = condition("서비스 기술 지원", "duties", ())
        task.update(final="확인 필요", flags=["근거 없음"])
        def project(text):
            return dict(entry(text, "a"), sources=[dict(section="experience")])
        policy.related_junior_work({"t": task}, [project("시스템 운영")], {})
        self.assertEqual(task["final"], "확인 필요")
        policy.related_junior_work({"t": task}, [project("시스템 운영 및 오류 복구")], {})
        self.assertEqual((task["ids"], task["final"]), ([1], "부분 충족"))
        self.assertNotIn("근거 없음", task["flags"])

    def test_operations_transfer_is_partial_only(self):
        for part, level in [("인프라 운영 및 유지보수", "부분 충족"), ("IDC 서비스 관리", "확인 필요")]:
            task = condition(part, "duties", (1,))
            policy.check_context(task, [entry("시스템 운영 및 오류 복구", "a")])
            self.assertEqual(task["final"], level)

    def test_specific_work_needs_more_than_license_or_loading(self):
        for part, weak, direct in [
            ("화물차 실운전 가능자", "1종 보통 운전면허", "화물차 운전 경험"),
            ("복잡한 업무 규칙을 SQL로 구현", "MySQL 적재", "업무 규칙을 SQL로 구현"),
        ]:
            for text, expected in [(weak, "확인 필요"), (direct, "충족")]:
                task = condition(part, ids=(1,))
                policy.check_context(task, [entry(text, "a")])
                self.assertEqual(task["final"], expected, task)

    def test_basic_knowledge_is_scoped_to_the_named_skill(self):
        from src.analysis.conditions import assess
        for skill, text, expected in [
            ("Python 기초", "Python 크롤러 개발", "충족"),
            ("SQL 기초", "MySQL 조회 및 적재", "충족"),
            ("SQL 기초", "MySQL", "확인 필요"),
            ("Kubernetes 기초", "Docker 운영", "확인 필요"),
            ("ABAP 기초", "Python 자동화", "확인 필요"),
        ]:
            self.assertEqual(assess(condition(skill), text, "충족"), expected, skill)

    def test_unresolved_technical_requirement_blocks_positive_review(self):
        for part in ("REST API 기본 이해", "LLM, RAG 등 생성형 AI 구조에 대한 이해",
                     "Git 기반 협업 경험", "SQL 활용 가능"):
            for level in ("부분 충족", "확인 필요"):
                task = dict(condition(part), final=level)
                tasks = {"degree": condition("학사"), "skill": task}
                for junior in (False, True):
                    self.assertEqual(policy.application_opinion("지원", tasks, [], {policy.REQUIRED: []},
                                                              entry_allowed=junior), "보류", part)
                task["group"] = "preferred"
                self.assertEqual(policy.application_opinion("지원", tasks, [], {policy.REQUIRED: []}), "지원")

    def test_named_tool_needs_the_requested_work(self):
        for part, mention, action in [
            ("Git 기반 협업 경험", "코드를 Git으로 관리", "팀원과 PR 코드 리뷰"),
            ("REST API 설계 경험", "REST API 호출", "인터페이스 설계"),
            ("Docker 운영 경험", "Docker 설치", "컨테이너 운영"),
        ]:
            for project, expected in [("other", "보류"), ("same", "지원")]:
                task = condition(part)
                policy.check_context(task, [entry(mention, "same"), entry(action, project)])
                self.assertEqual(policy.application_opinion("지원", {"skill": task}, [], {policy.REQUIRED: []}),
                                 expected, part)

    def test_skills_list_alone_is_not_proof_of_team_work(self):
        task = condition("Git 기반 협업 경험", ids=[1])
        policy.check_context(task, [dict(entry("Git, PR, 코드 리뷰", "tools"), sources=[{"section": "skills"}])])
        self.assertNotEqual(task["final"], "충족")

    def test_programming_basics_require_explicit_alternative_and_project(self):
        for part, matches in [
            ("ABAP 기본 개념 이해", False),
            ("ABAP 및 프로그래밍 언어의 기본 개념 이해", False),
            ("ABAP 또는 프로그래밍 언어의 기본 개념을 이해하시는 분", True),
            ("ABAP 또는 프로그래밍 기초", True),
            ("ABAP 또는 프로그래밍 기초 및 SAP 운영 경험", False),
        ]:
            for section, text in [("skills", "Python"), ("projects", "Python 공부 예정"),
                                  ("projects", "Python으로 프로그램 개발 예정"),
                                  ("experience", "Python으로 검사 도구 개발")]:
                task = dict(condition(part, ids=[]), final="확인 필요", flags=["근거 없음"])
                selected = {}
                evidence = dict(entry(text, "dev"), sources=[{"section": section}])
                policy.review_capabilities({"t": task}, [part], [evidence], selected)
                supported = matches and section == "experience"
                self.assertEqual(task["final"] == "충족", supported, (part, text))
                self.assertEqual(task["ids"], [1] if supported else [])
                self.assertEqual(bool(selected), supported)
                if supported:
                    self.assertNotIn("근거 없음", task["flags"])
                    self.assertEqual(task["experience_ids"], ["dev"])

    def test_product_outcomes_require_one_project(self):
        for part, first, second in [
            ("고객 제품의 기술 결정과 개발·배포·운영을 책임진 경험",
             "고객 제품 기술 결정 및 개발·배포·운영 참여", "개발 책임"),
            ("고객 문제를 발견하고 여러 고객용 제품으로 발전시킨 경험",
             "고객 문제 발견", "여러 고객용 제품으로 발전"),
            ("AI 에이전트로 제품을 개발하고 품질을 검증한 경험",
             "AI 에이전트로 제품 개발", "품질 검증"),
        ]:
            for project, expected in [("b", "보류"), ("a", "지원")]:
                task = condition(part)
                policy.check_context(task, [entry(first, "a"), entry(second, project)])
                decision = policy.application_opinion("지원", {"t": task, "ok": condition("학사")},
                                                      [], {policy.REQUIRED: []})
                self.assertEqual(decision, expected, part)
                self.assertEqual(task["final"] == "충족", project == "a")

    def test_participation_scope_and_equivalent_experience(self):
        for part, text, expected in [
            ("프로젝트 리딩 필수", "프로젝트 참여", False),
            ("프로젝트 리딩 필수", "프로젝트 총괄", True),
            ("대규모 서비스 배포 필수", "개인 서비스 배포", False),
            ("Kubernetes 운영 또는 동등한 실무 경험", "Docker 운영", False),
            ("Kubernetes 운영 또는 동등한 실무 경험", "OpenShift 운영", True),
        ]:
            task = condition(part, ids=[1])
            policy.check_context(task, [entry(text, "a")])
            self.assertEqual(task["final"] == "충족", expected, part)

    def test_knowledge_scope(self):
        for part, text, expected in [
            ("강화학습 기초", "딥러닝 모델 학습", "확인 필요"),
            ("REST 기초", "외부 API 호출", "부분 충족"),
        ]:
            task = condition(part, ids=[1])
            policy.review_capabilities({"test": task}, [part], [entry(text, "a")], {})
            self.assertEqual(task["final"], expected)

    def test_missing_past_work_is_independent_of_wording(self):
        for part in ("프로젝트 리딩 필수", "대규모 서비스 배포 필수", "Kubernetes 운영 경험이 있는 분",
                     "Kubernetes 운영 또는 동등한 실무 경험", "Kubernetes 운영 경험 필수"):
            task = condition(part)
            task["final"] = "확인 필요"
            for junior in (True, False):
                self.assertEqual(policy.application_opinion("지원", {"ok": condition("학사"), "t": task},
                                 [], {policy.REQUIRED: [part]}, entry_allowed=junior), "보류", part)

    def test_after_screening_assignment_is_visible_even_if_not_extracted(self):
        for lines, predicted in [
            (["서류 통과 후 사전과제 제공, 면접 전 제출"], []),
            (["서류전형 통과 후 사전과제 배포", "화상 면접 전 제출"], [1, 2]),
        ]:
            q = policy.summarize({}, [], dict(explicit=[], needs_review=predicted), [], lines)
            self.assertFalse(q[policy.REQUIRED])
            self.assertEqual([row["quote"] for row in q[policy.INFO]], lines)

    def test_specific_work_needs_evidence_from_one_project(self):
        for part, unrelated, direct in [
            ("오픈소스 모델을 수정·학습시켜 본 경험", ["오픈소스 모델 실행", "분류 모델 수정 및 학습"],
             "오픈소스 모델을 수정하고 추가 학습"),
            ("STT 모델 파인튜닝", ["음성 인식 결과 대조", "의료 영상 모델 학습"], "STT 모델 파인튜닝"),
            ("Splunk 구축·운영", ["수집 시스템 구축 및 운영", "기술지원"], "Splunk 구축 및 운영"),
            ("상용 또는 오픈소스 WAS 운영", ["수집 오류 대응", "데이터 적재"], "WAS 운영"),
        ]:
            with self.subTest(part=part):
                task = condition(part)
                policy.check_context(task, [entry(v, str(i)) for i, v in enumerate(unrelated)])
                self.assertNotEqual(task["final"], "충족")
                task = condition(part, ids=(1,))
                policy.check_context(task, [entry(direct, "project")])
                self.assertEqual(task["final"], "충족")

    def test_separate_entry_and_experienced_requirements(self):
        rows = [{"text": "총 경력 1년 2개월", "sources": [{"section": "total_experience"}]}]
        senior = ["[경력]", "- 기술지원 관련 10년 이상~15년 이하 경력자"]
        junior = ["[신입]", "- 초대졸 이상"]
        for tracks in (junior + senior, senior + junior):
            checks = policy.seniority(["자격요건", *tracks, "우대사항"], rows)
            self.assertTrue(checks[0]["exception"])
            self.assertEqual(checks[0]["minimum_months"], 120)
        for other in (["신입 교육 제공"], junior + ["자격요건"]):
            self.assertFalse(policy.seniority(other + senior, rows)[0]["exception"])
        self.assertFalse(policy.seniority(junior + senior + ["[공통]", "경력 5년 이상"], rows)[-1]["exception"])
        self.assertFalse(policy.seniority(junior + senior + ["[공통]", "경력 10년 이상"], rows)[0]["exception"])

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

    def test_minimum_and_alternatives(self):
        rows = [{"text": "총 경력 1년 2개월", "sources": [{"section": "total_experience"}]}]
        for lines, months in [
            (["경력 2~7년"], 24), (["4년 이상의 데이터 수집 경험"], 48),
            (["ㆍ2년 이상의 영업부터", "계약 체결까지 경력이 필요"], 24),
            (["개발 실무 경력 3년 이상 (신입 제외)"], 36),
            (["경력 2~8년", "관련 경력 2년 이상", "운영 경험 2년 이상 또는 이에 준하는 역량"], 24),
        ]:
            check, = policy.seniority(lines, rows)
            self.assertFalse(check["exception"], lines)
            self.assertEqual(check["minimum_months"], months)
        for detail in ["2~4년 내외의 개발 경력 또는 이에 준하는 역량", "신입 또는 관련 경력 5년 이하"]:
            self.assertTrue(policy.seniority(["경력 2~4년", detail], rows)[0]["exception"])
        self.assertFalse(policy.seniority(["신입·경력 3~7년", "우대사항", "경력 4년 이상"], rows))

    def test_degree_alternative_and_preference(self):
        entries = [{"text": "학사 졸업", "sources": [{"section": "education"}]}]
        for lines in [["학력", "석사 이상", "석사 또는 동등한 실무 경력"], ["우대사항", "석사 이상"]]:
            checks = policy.education_checks(lines, entries)
            self.assertTrue(checks)
            self.assertNotEqual(policy.application_opinion("지원", {}, [], {}, checks), "비추천")

    def test_voice_ui_is_not_speech_data_processing(self):
        part = "대규모 음성 데이터 처리 경험"
        for evidence, expected in [("음성 안내 앱 개발", "확인 필요"), (part, "충족")]:
            task = condition(part, ids=[1])
            policy.check_context(task, [entry(evidence, "app")])
            self.assertEqual(task["final"], expected)

    def test_junior_review_requires_related_evidence(self):
        for part, junior, related, expected in [
            ("ABAP 개발의 기본 개념 이해", "신입", True, "보류"),
            ("리눅스 기본 명령 사용 가능", "경력 무관", True, "보류"),
            ("AI, MCP, Kubernetes 사용 경험", "신입", True, "보류"),
            ("MCP, Kubernetes 사용 경험", "신입", True, "보류"),
            ("기본 개념과 실무 개발 경험", "신입", True, "보류"),
            ("ABAP 기본 개념 이해", "경력무관(신입 제외)", True, "보류"),
            ("ABAP 기본 개념 이해", "신입", False, "보류"),
            ("교육 이수자", "신입", True, "보류"),
        ]:
            tasks = {"a": condition("오류 진단" if related else "학사", ids=[1]),
                     "b": condition(part, ids=[1])}
            tasks["b"].update(final="확인 필요", missing_required_skill=[["tool"]], line=2)
            policy.review_entry_requirements(tasks, [junior, part], [entry("AI 오류 분석", "p")])
            decision = policy.application_opinion("지원", tasks, [], {policy.REQUIRED: [part]})
            self.assertEqual(decision, expected, part)
            self.assertEqual(tasks["b"]["final"], "확인 필요")
            self.assertEqual(policy.application_opinion("보류", tasks, [], {}), "보류")
            self.assertEqual(policy.application_opinion("지원", tasks, [{"exception": False}], {}), "비추천")

    def test_remote_server_load_is_not_backend_development(self):
        for text, expected in [("수집 대상 서버 부하 대응", "확인 필요"), ("Python 서버 개발 및 운영", "충족")]:
            row = condition("Python으로 서버를 개발하고 운영한 경험", ids=[1])
            policy.check_context(row, [entry(text, "project")])
            self.assertEqual(row["final"], expected)

    def test_domain_evidence(self):
        for part in ["신약개발 연구 경력", "신용평가 모형 개발 경험", "Monitoring, Logging, Tracing 구축 경험"]:
            task = condition(part, ids=[1])
            policy.check_context(task, [entry("데이터 수집 시스템 개발", "work")])
            self.assertEqual(task["final"], "확인 필요")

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
        for text, ok in [("날씨 API 조회", False), ("LLM API를 서비스에 붙여 운영", True)]:
            task = condition("LLM API를 서비스에 붙여 실제로 작동시켜 본 경험")
            policy.check_context(task, [entry(text, "shop"), entry("LLM 평가", "other")])
            self.assertEqual(task["final"] == "충족", ok)
        task = condition("LLM API 활용")
        policy.check_context(task, [entry("날씨 API 조회", "shop"), entry("LLM 평가", "other")])
        self.assertEqual(task["final"], "부분 충족")

    def test_alternative_before_year_does_not_waive_minimum(self):
        rows = [{"text": "경력 총 1년", "sources": [{"section":"total_experience"}]}]
        self.assertFalse(policy.seniority(["개발 또는 설계 경력 5년 이상"], rows)[0]["exception"])
        self.assertFalse(policy.seniority(["총 2년 이상의 개발, 운영 또는 구축 관련 실무를 경험하신 분"],
                                          rows)[0]["exception"])
        self.assertTrue(policy.seniority(["관련 경력 2년 이상 또는 이에 준하는 개발 경험"], rows)[0]["exception"])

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
