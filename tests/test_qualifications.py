import unittest

from src import analyze_posting as app
from src.analysis import review_policy as policy


def degree(lines, *records):
    entries = [dict(text=t, sources=[dict(section="education")]) for t in records]
    return policy.education_checks(lines, entries)


class Evidence(unittest.TestCase):
    def test_aws_certification_requires_matching_credential(self):
        part = "AWS Certified (Solutions Architect, DevOps Engineer 등) 자격증 보유자"
        for text in ("정보처리기사 SQLD OPIc", "AWS 인프라 운영", "AWS Certified 교육 수강",
                     "AWS Certified Solutions Architect 준비 중"):
            self.assertEqual(app.assess(dict(part=part), text, "충족"), app.UNKNOWN)
        self.assertEqual(app.assess(dict(part=part), "AWS Certified Solutions Architect 취득", "충족"), "충족")

    def check(self, part, rows, expected, group="preferred"):
        entries = [dict(text=t, spans=[dict(start=0, end=len(t), experience=k)] if k else [])
                   for k, t in rows]
        task = dict(part=part, group=group, ids=list(range(1, len(rows)+1)),
                    flags=[], final="충족", level="충족", review_level="충족")
        policy.check_context(task, entries)
        policy.triage(task)
        self.assertEqual(task["final"], expected, part)
        if expected != "충족":
            self.assertNotEqual(task["priority"], policy.CLEAR)

    def test_language(self):
        score = [(None, "OPIc IM3 영어")]
        self.check("영어 업무 소통 가능", score, "부분 충족")
        self.check("일본어 회화", score, "확인 필요")
        self.check("영어 회의 경험", score, "확인 필요")
        self.check("일본어 또는 영어 회화 가능", [("a", "영어로 고객 상담 진행")], "충족")
        self.check("영어 및 일본어 회화", [("a", "영어로 고객 상담 진행")], "부분 충족")
        self.check("영문 메일 작성 경험", [("a", "영문 이메일 작성")], "충족")
        self.check("영어 회의 경험", [("a", "영문 메일 작성")], "확인 필요")
        self.check("OPIc IM 이상", score, "충족")
        self.check("OPIc AL 이상", score, "확인 필요")
        self.check("일본어 오픽 IM 이상", score, "확인 필요")
        self.check("영어 회의 경험", [("a", "영어 회의 경험 없음")], "확인 필요")
        self.check("영어 회의 경험", [("a", "영어 성적 보유. 사내 회의 진행")], "확인 필요")
        self.check("영어 업무 커뮤니케이션", [(None, "영어 OPIc Intermediate Low")],
                   "부분 충족", "required")

    def test_retrieval(self):
        q = "검색 증강 생성 검색 성능 개선"
        self.check(q, [("x", "생성 답변 평가")], "확인 필요")
        self.check(q, [("x", "RAG 구축"), ("y", "검색 정확도 개선")], "부분 충족")
        self.check(q, [("x", "RAG 구축"), ("x", "검색 정확도 개선")], "충족")
        self.check("RAG 구축", [("x", "검색한 문서를 프롬프트에 넣어 답변 생성 구현")], "충족")
        self.check("RAG 개발", [("x", "RAG 개념 공부")], "부분 충족")
        self.check("RAG 이해", [("x", "검색증강생성 구조 학습")], "충족")
        self.check("임베딩 및 벡터 검색 경험", [("x", "문장 벡터화 구현")], "부분 충족")
        self.check("임베딩 또는 벡터 검색 경험", [("x", "문장 벡터화 구현")], "충족")
        self.check("LLM API, RAG, 벡터 검색 학습", [("x", "일반 API 호출 및 모델 출력 검수")],
                   "확인 필요", "required")
        self.check("임베딩, RAG 이해 또는 학습", [("a", "RAG 학습")], "부분 충족")
        self.check("RAG 검색 품질 개선", [("a", "RAG 검색 후 답변 문체를 개선")], "부분 충족")
        self.check("RAG 구축", [("a", "RAG 개념 공부. 웹 서버 구축")], "부분 충족")
        self.check("RAG 검색 성능 개선", [("a", "RAG 검색 성능 개선 예정")], "부분 충족")
        self.check("RAG 프레임워크 사용", [("a", "LangChain으로 검색 도구 구현")], "충족")
        self.check("벡터 검색 개발", [("x", "코사인 유사도 검색 구현")], "충족")


class Education(unittest.TestCase):
    def test_split_header(self):
        for minimum in ("대졸(2,3년)", "대졸(4년)", "학사", "전문학사", "고졸"):
            with self.subTest(minimum=minimum):
                row, = degree(["학력", minimum, "이상", "자격요건"], "4년제 대학 졸업")
                self.assertEqual((row["final"], row["lines"]), ("충족", [1, 2, 3]))

    def test_limits(self):
        for req, proof, expected in [
            ("석사 이상", "학사 졸업", "미충족"), ("박사", "석사 취득", "미충족"),
            ("대졸(4년)", "전문대 졸업", "미충족"), ("학사", "대학교 졸업예정", "확인 필요"),
            ("학사", "대학교 재학", "확인 필요"), ("석사", "석사 과정 수료", "확인 필요"),
            ("학사 이상 (졸업예정자 가능)", "대학교 졸업예정", "충족"),
            ("학사 이상", "박사 학위 취득", "충족"), ("학사 이상", "", "확인 필요"),
            ("학사 이상 또는 동등 경력", "고등학교 졸업", "확인 필요")]:
            with self.subTest(req=req, proof=proof):
                row, = degree(["학력: "+req], proof)
                self.assertEqual(row["final"], expected)

    def test_ignore_and_major(self):
        self.assertFalse(degree(["학력", "학력무관", "졸업증명서 제출"]))
        self.assertFalse(degree(["학력", "대학교 졸업증명서 제출"]))
        row, = degree(["최종 학력", "", "학사 이상 전공 무관"], "학사 취득")
        self.assertEqual(row["final"], "충족")
        row, = degree(["학력", "학사 이상", "컴퓨터공학 전공 필수"], "대학교 졸업 역사학과")
        self.assertEqual(row["degree"], "충족")
        self.assertEqual(row["final"], "확인 필요")

    def test_inline_level(self):
        row, = degree(["우대사항", "• 석사 학위 소지자"], "대학교 대학원 석사 취득")
        self.assertEqual((row["group"], row["final"]), ("preferred", "충족"))
        row, = degree(["학력", "학사 이상"], "학사 과정")
        self.assertEqual(row["final"], "확인 필요")
        self.assertEqual(app.assess({"part": "석사학위"}, "대학교(4년제) 졸업", "충족"), app.UNKNOWN)
        self.assertEqual(app.assess({"part": "대졸(4년) 이상"}, "고등학교 졸업", "충족"), app.UNKNOWN)


class ConditionRecoveryTests(unittest.TestCase):
    def test_duplicate_and_compound(self):
        from src.analysis.conditions import split_conditions
        lines = ["주요업무", "- 서버 개발", "- 학사 이상 (석사 우대)"]
        duty = dict(line=2, parts=[lines[1]])
        degree = dict(line=3, parts=[lines[2]])
        posting = dict(duties=[duty, duty], additional=[duty], required=[degree],
                       preferred=[dict(line=3, parts=["석사 우대"])])
        tasks = split_conditions(posting, lines)
        self.assertEqual(len(tasks), 3)
        self.assertEqual(tasks["L2_1"]["group"], "duties")
        self.assertEqual(tasks["L3_1"]["part"], "- 학사 이상")
        self.assertEqual(tasks["L3_2"]["part"], "석사 우대")
        self.assertEqual(tasks["L3_2"]["quote"], lines[2])

    def test_recover_headings_without_greeting(self):
        from src.analysis.conditions import recover_sections
        lines = ["주요업무", "[핵심 업무]", ". 시스템 설계", "안녕하세요", "- 회사 소개",
                 "주요요건", "- 대졸 이상", "- 경력 무관", "- 관련 경험 우대", "근무조건", "- 급여"]
        posting = dict(required=[], preferred=[], duties=[])
        recover_sections(posting, lines)
        self.assertEqual({g: [row["line"] for row in rows] for g, rows in posting.items()},
                         {"duties": [3], "required": [7], "preferred": [9]})

    def test_nested_preference_keeps_mandatory_subject(self):
        from src.analysis.conditions import split_conditions
        lines = ["관련 학과 (인공지능(AI)학과 우대)"]
        row = dict(line=1, parts=lines)
        result = split_conditions(dict(required=[row], preferred=[row], additional=[], duties=[]), lines)
        self.assertEqual(result["L1_1"]["part"], "관련 학과")
        self.assertEqual(result["L1_2"]["part"], "인공지능(AI)학과 우대")

    def test_empty_extraction_recovers_duties_only(self):
        from src.analysis.conditions import duty_bullets
        lines = ["📋 주요업무", "• 제품 검수", "• 개발팀 소속", "자격요건", "• 신입"]
        self.assertEqual(duty_bullets(lines), [{"line": 2, "parts": [lines[1]]}])
        self.assertFalse(duty_bullets(lines[3:]))
