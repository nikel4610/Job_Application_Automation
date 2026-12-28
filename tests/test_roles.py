import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import analyze_posting as engine, daily, daily_report, export_obsidian, job_store
from src.analysis.roles import split_roles, recommendation_block


class PositionTests(unittest.TestCase):
    def test_numbered_positions_keep_shared_requirements(self):
        lines = ["회사", "개발 채용", "주요업무", "분야별 1명 모집", "1. 서비스 개발 담당자",
                 "- 사내 프로그램 개선", "2. 데이터 개발 담당자", "- 데이터 수집", "자격요건", "학사 이상"]
        self.assertTrue(engine.needs_split(lines))
        a, b = split_roles(lines)
        self.assertEqual(a["role"], "서비스 개발 담당자")
        self.assertNotIn("데이터 수집", a["text"])
        self.assertIn("학사 이상", b["text"])
        self.assertFalse(engine.needs_split(["회사", "개발자", "주요업무", "1. 개발", "- 개발",
                                             "2. 테스트", "- 테스트", "자격요건", "학사 이상"]))

    def test_bracketed_roles_keep_distinct_experience(self):
        lines = ["회사", "채용", "【서버 운영】 ※정보팀", "1.주요업무", "- 운영", "2.학력 및 경력: 2년",
                 "=====", "【서비스 구축】", "1.주요업무", "- 구축", "2.학력 및 경력: 5년", "[공통 사항]", "정규직"]
        a, b = split_roles(lines)
        self.assertEqual(b["role"], "서비스 구축")
        self.assertNotIn("5년", a["text"])
        self.assertNotIn("2년", b["text"])
        self.assertIn("정규직", a["text"])

    def test_nested_recovery_requires_complete_open_sections(self):
        lines = ["회사", "채용", "경력", "경력무관(신입포함)", "학력", "학력무관",
                 "근무형태", "정규직", "근무지역", "서울", "주요업무", "• 서버 엔지니어",
                 "- 유지보수", "• 보안 엔지니어", "- 보안 점검", "자격요건", "경력 무관",
                 "학력무관, 졸업 예정자 지원가능", "근무조건", "정규직"]
        part = split_roles(lines)[0]
        body = part["text"].splitlines()
        tasks = {"a": dict(group="duties", line=12)}
        self.assertTrue(engine.verified_nested_body(part, body, tasks))
        self.assertFalse(engine.verified_nested_body(part, body, {}))
        self.assertFalse(engine.verified_nested_body(part, body + ["자격증 필수"], tasks))
        body[13] = "경력 3년"
        self.assertFalse(engine.verified_nested_body(part, body, tasks))

    def test_nested_positions_share_requirements_only(self):
        lines = ["회사", "기술직", "주요업무", "• 서버 엔지니어", "- 서버 운영",
                 "• 보안 엔지니어", "- 보안 점검", "자격요건", "- 학사", "근무조건", "정규직"]
        parts = engine.role_parts({"text": "\n".join(lines)})
        self.assertEqual([(p["start"], p["end"]) for p in parts], [(4, 5), (6, 7)])
        for p in parts:
            self.assertIn("- 학사", p["text"])
            self.assertEqual(p["text"].splitlines()[p["detail_start"]-1:p["detail_end"]],
                             ["주요업무", lines[p["end"]-1]])
        self.assertNotIn("보안", parts[0]["text"])
        self.assertNotIn("서버", parts[1]["text"])
        for replacement in ("• 보안 점검", "• 서버 엔지니어"):
            self.assertFalse(split_roles(lines[:5] + [replacement] + lines[6:]))
        self.assertFalse(split_roles(lines[:4] + lines[5:]))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(engine, "DATA", self.root))
        self.text = (
            "회사\n분야별 채용\n공통 자격요건\n- 학사\n"
            "개발팀\n담당업무\n- 플랫폼 개발\n자격요건\n- 프로그래밍\n"
            "영업팀\n주요업무\n- 고객 발굴\n지원자격\n- 제안서 작성\n"
            "평택 운영팀\n주요업무\n- 시설 관리\n지원자격\n- 교대근무\n"
            "근무조건\n정규직\n마감일 2099.01.01 12:00"
        )
        self.job = dict(platform="saramin", id="12", company="회사", role="분야별 채용",
                        text=self.text, url="https://www.saramin.co.kr/job-search/view?rec_idx=12",
                        collected_at=job_store.now())

    def test_common_and_distinct_conditions(self):
        parts = engine.role_parts(self.job)
        self.assertEqual([p["role"] for p in parts], ["개발팀", "영업팀", "평택 운영팀"])
        for i, part in enumerate(parts):
            for token in ("학사", "정규직", "2099.01.01"):
                self.assertIn(token, part["text"])
            for j, token in enumerate(("프로그래밍", "제안서", "교대근무")):
                self.assertEqual(token in part["text"], i == j)
        self.assertEqual(recommendation_block(parts[-1]), "서울 외 근무지")

    def test_link_layout_and_repeated_title(self):
        lines = ("회사\n채용\n개발 (신입)\n상세 확인 및 지원하기 →\n주요 업무\n- 개발\n"
                 "경력\n개발 (경력)\n상세 확인 및 지원하기 →\n주요 업무\n- 설계\n전형 절차\n면접").splitlines()
        parts = split_roles(lines)
        self.assertEqual(len(parts), 2)
        self.assertNotIn("경력", parts[0]["text"])
        self.assertIn("면접", parts[1]["text"])
        lines[7] = lines[2]
        self.assertFalse(split_roles(lines))

    def test_duty_only_links_do_not_turn_interviews_into_qualifications(self):
        source = dict(self.job, text=(
            "회사\n직무별 채용\n서비스 기획\n상세 확인 및 지원하기 →\n주요 업무\n- 리서치\n"
            "플랫폼 개발\n상세 확인 및 지원하기 →\n주요 업무\n- 플랫폼 관리\n전형 절차\n면접"
        ))
        parts = engine.role_parts(source)
        self.assertEqual(len(parts), 2)
        for part in parts:
            lines = part["text"].splitlines()
            data = {"required": [{"line": len(lines), "parts": ["면접"]}],
                    "preferred": [], "additional": [], "duties": []}
            engine.restore_role_sections(data, lines, part)
            self.assertFalse(data["required"])
            self.assertEqual(len(data["duties"]), 1)

        output = {"prediction": {"decision": "지원", "recommendation": "automation", "checks": []},
                  "evidence": {}, "profile": {"kind": "extended"}}
        with patch.object(engine, "analyze_single", side_effect=lambda *args: json.loads(json.dumps(output))):
            pred = engine.analyze_roles(source, parts, {}, None, None)["prediction"]
        self.assertEqual(pred["decision"], "보류")
        self.assertTrue(all("상세 링크" in r["hold_reason"] for r in pred["roles"]))
        output["prediction"]["decision"] = "비추천"
        with patch.object(engine, "analyze_single", side_effect=lambda *args: json.loads(json.dumps(output))):
            roles = engine.analyze_roles(source, parts, {}, None, None)["prediction"]["roles"]
            self.assertTrue(all(r["decision"] == "보류" for r in roles))
            output["prediction"]["tenure_checks"] = [{"exception": False}]
            roles = engine.analyze_roles(source, parts, {}, None, None)["prediction"]["roles"]
            self.assertTrue(all(r["decision"] == "비추천" and "hold_reason" not in r for r in roles))

    def test_stack_table_preserves_column_and_explicit_requirement(self):
        source = self.root / "stack.html"
        source.write_text(
            '<div class="user_content"><table><tr><th>담당업무</th><th>기술 스택</th><th>우대사항</th></tr>'
            '<tr><td>서버 운영</td><td>가상화<br>Linux 필수</td><td>기사</td></tr></table></div>', encoding="utf8")
        lines = ["회사", "담당업무", "기술 스택", "우대사항", "서버 운영", "가상화", "Linux 필수", "기사"]
        self.assertEqual(engine.stack_columns(lines, [source]),
                         {5: "duties", 6: "additional", 7: "required", 8: "preferred"})
        self.assertEqual(engine.stack_columns(lines[:-1], [source]), {})
        self.assertEqual(engine.stack_columns(lines + lines, [source]), {})

    def test_department_is_not_a_requirement(self):
        source = self.root / "table.html"
        source.write_text(
            '<div class="user_content"><table><tr><th>근무부서</th><th>담당업무</th>'
            '<th>자격요건</th><th>우대사항</th></tr><tr><td>웹<br>개발팀</td>'
            '<td>서버 개발</td><td>DB 활용</td><td>경력 1년</td></tr><tr></tr></table></div>', encoding="utf8")
        lines = ["근무부서", "담당업무", "자격요건", "우대사항", "웹", "개발팀", "서버 개발", "DB 활용", "경력 1년"]
        self.assertEqual(engine.stack_columns(lines, [source]),
                         {5: "department", 6: "department", 7: "duties", 8: "required", 9: "preferred"})
        self.assertEqual(engine.stack_columns(lines[:-1], [source]), {})

    def test_saved_table_must_match_revision(self):
        source = self.root / "table.html"
        source.write_text(
            '<div class="user_content"><table><tr><th>모집부문</th><th>담당업무</th>'
            '<th>지원자격 및 우대사항</th></tr><tr><td>기획</td><td>자료 조사</td><td>통계</td></tr>'
            '<tr><td>영업</td><td>수주</td><td>외국어</td></tr></table></div>', encoding="utf8")
        lines = "회사\n전 부문\n모집부문\n담당업무\n지원자격 및 우대사항\n기획\n자료\n조사\n통계\n영업\n수주\n외국어".splitlines()
        parts = split_roles(lines, [source])
        self.assertEqual([p["role"] for p in parts], ["기획", "영업"])
        self.assertIn("담당업무\n자료\n조사", parts[0]["text"])
        self.assertNotIn("통계", parts[1]["text"])
        lines[-1] = "변경된 조건"
        self.assertFalse(split_roles(lines, [source]))

    def test_recover_only_this_positions_bullets(self):
        part = engine.role_parts(self.job)[0]
        lines = part["text"].splitlines()
        duty = lines.index("- 플랫폼 개발")+1
        required = lines.index("- 프로그래밍")+1
        data = {"required": [{"line": duty, "parts": ["플랫폼 개발"]}],
                "duties": [], "preferred": [], "additional": []}
        restored = engine.restore_role_sections(data, lines, part)
        self.assertEqual(restored, [required])
        self.assertEqual([r["line"] for r in data["duties"]], [duty])
        self.assertEqual([r["line"] for r in data["required"]], [required])

    def test_unmarked_shared_location_and_contract(self):
        text = self.text.replace("공통 자격요건", "근무지역\n서울\n공통 자격요건")
        text = text.replace("- 고객 발굴", "- 고객 발굴\n고용형태: 계약직")
        parts = split_roles(text.splitlines())
        self.assertTrue(all("근무지역\n서울" in p["text"] for p in parts))
        self.assertIsNone(recommendation_block(parts[0]))
        self.assertEqual(recommendation_block(parts[1]), "정규직 직접 지원 미확인")

    def test_grouped_recommendations_and_cache(self):
        with job_store.database(self.root) as db:
            job_store.save_job(db, self.job)
            db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?)",
                       ("saramin", "12", 1, "001.json", "fake", "extended", '{"decision":"지원"}'))
            self.assertFalse(daily.analyzed(db, job_store.current(db, ("saramin", "12"))))

        def single(job, *args):
            resume = "data_engineer" if job["role"] == "개발팀" else "automation"
            return dict(prediction=dict(role=job["role"], decision="지원", recommendation=resume,
                                        checks=[], review_queue={}), evidence={"name": job["role"]},
                        profile={"kind": "extended"})

        with patch.object(engine, "analyze_single", side_effect=single) as runner:
            path = engine.analyze(self.job, {}, self.root / "results/saramin/12")
        self.assertEqual(runner.call_count, 3)
        data = json.loads(path.read_text(encoding="utf8"))
        self.assertEqual(data["source"], self.job)
        self.assertEqual(len(data["evidence"]["roles"]), 3)
        self.assertEqual(data["prediction"]["roles"][-1]["decision"], "비추천")
        row = {"id": "12", "status": "pending", "career": ""}
        daily.process(self.root, row)
        self.assertEqual(row["role_count"], 3)
        state = {"queue": [row]}
        (self.root / "daily").mkdir()
        path, count, issues = daily_report.write_report(self.root, "2098-01-01", state)
        text = path.read_text(encoding="utf-8-sig")
        self.assertEqual((count, issues), (1, 0))
        self.assertEqual(text.count("rec_idx=12"), 1)
        self.assertIn("개발팀 · 지원 · data_engineer", text)
        self.assertIn("영업팀 · 지원 · automation", text)
        self.assertNotIn("평택", text)
        with job_store.database(self.root) as db:
            _, lines = export_obsidian.snapshot(self.root, "2098-01-01", {"items": [], "searches": []}, state, db)
        summary, details = "\n".join(lines).split("## 공고별 확인 사항")
        self.assertIn("개발팀<br>영업팀", summary)
        self.assertNotIn("평택", summary)
        self.assertIn("서울 외 근무지", details)
        self.assertIn("분석 직무 3개", summary)
