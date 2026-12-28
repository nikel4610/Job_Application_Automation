"""Keep project evidence separate from internal checks and user-facing questions."""

import hashlib
import re
from collections import defaultdict

from . import evidence_checks

REQUIRED = "필수 확인"
INFO = "참고"
CLEAR = "확인 완료"


def attach_spans(entries, mapping):
    """Offsets are relative to reviewed, normalized profile text, never the PDF bytes."""
    for i, entry in enumerate(entries, 1):
        text = entry["text"]
        digest = hashlib.sha256(text.encode()).hexdigest()
        if mapping is None:
            # Never merge unrelated rows when a reviewed map is unavailable.
            spans = [{"start": 0, "end": len(text), "experience": f"row-{i}"}]
        elif digest not in mapping:
            raise ValueError("Profile changed: review experience_map.json before running")
        else:
            spans = mapping[digest]
        last = 0
        for span in spans:
            a, b = span["start"], span["end"]
            if not (last <= a < b <= len(text)) or not span["experience"]:
                raise ValueError("Invalid experience span")
            last = b
        entry["spans"] = spans


def grouped_evidence(task, entries):
    groups = defaultdict(list)
    for ref in task["ids"]:
        entry = entries[ref - 1]
        for span in entry["spans"]:
            groups[span["experience"]].append(entry["text"][span["start"] : span["end"]])
    return {key: "\n".join(values) for key, values in groups.items()}


def linked_actions(part):
    # Independent technologies may come from different jobs. Require common
    # provenance only for an action on the same object or an explicit tool-use link.
    actions = []
    if re.search("오류|장애|트러블슈팅", part) and re.search("연동|연결|구축|개발", part):
        actions.append(
            (
                "장애 분석",
                r"트러블슈팅|(?:오류|장애(?!인|물)|에러).{0,35}"
                r"(?:분석|원인|대응|파악|진단|해결|복구|추적)|"
                r"(?:분석|대응|진단|복구).{0,18}(?:오류|장애(?!인|물))",
            )
        )
        if not re.search("API|웹훅", part, re.I):
            actions.append(("시스템 구축", r"연동|연결|구축|개발"))
    if re.search("구축|개발", part) and re.search(r"하고\s*운영|[·/]\s*운영|및\s*운영", part):
        actions.extend([("구축", "구축|개발|구현|배포"), ("운영", "운영|유지보수")])
    if re.search(r"(?:API|웹훅).{0,28}(?:연동|연결|호출|조회)", part, re.I):
        actions.append(
            (
                "외부 연동",
                r"(?:\bAPI|웹훅).{0,45}(?:호출|조회|연동|연결|요청|가져)|(?:호출|연동).{0,25}API",
            )
        )
    tools = re.findall(
        r"(?<![a-zA-Z])(Python|JavaScript|AWS|Azure|GCP|Java|파이썬)(?:으로|로|에서|을 활용|를 활용| 기반| 환경)",
        part,
        re.I,
    )
    if tools and not re.search(r"또는|혹은|이나\s|중\s*1", part):
        for tool in tools:
            actions.append(
                (tool, "python|파이썬" if tool.lower() in ("python", "파이썬") else re.escape(tool))
            )
        if "배포" in part:
            actions.append(("배포", "배포|서빙|deploy"))
    return list(dict.fromkeys(actions)) if len(actions) >= 2 else []


def tool_work_actions(part):
    """Check explicit tool-use requirements after splitting, without changing model input."""
    if not re.search(r"또는|혹은|동등|준하는|중 하나", part):
        git = r"(?<![a-z])git(?:hub|lab)?(?![a-z])"
        if re.search(git, part, re.I) and "협업" in part:
            return [("Git", git), ("공동 작업", r"풀\s*리퀘스트|pull request|merge request|코드\s*리뷰|"
                    r"(?<![a-z])(?:PR|MR)(?![a-z])|(?:팀원|동료|팀과).{0,20}(?:협업|공동 개발|브랜치|병합)|"
                    r"git(?:hub|lab)?(?:으로|을 활용해| 기반)\s*협업")]
        tool = re.search(r"(?<![a-z])(?:REST(?:ful)?\s*API|API|Docker|AWS|Linux|Airflow|Kafka|"
                         r"Redis|PostgreSQL|MySQL|SQL|DB|Spark)(?![a-z])", part, re.I)
        if tool and re.search(r"경험|실무|수행|필수|해\s*본", part):
            actions = [(name, name) for name in ("설계", "운영") if name in part]
            if actions and not re.search(r"배치|등의?\s", part):
                return [("기술", r"(?<![a-z])" + re.escape(tool[0]) + r"(?![a-z])"), *actions]
    excel = r"(?<![a-z])excel(?![a-z])|엑셀"
    sheets = r"google\s*sheets?(?![a-z])|구글\s*(?:시트|스프레드시트)"
    tools = [pattern for pattern in (excel, sheets) if re.search(pattern, part, re.I)]
    if (
        tools
        and re.search("정리|집계", part)
        and not re.search(rf"(?:{excel}|{sheets})\s*(?:등|외|같은)", part, re.I)
    ):
        if len(tools) == 2 and re.search("이나|또는|혹은|/", part):
            tools = ["|".join(tools)]
        return [(f"스프레드시트 도구 {i}", pattern) for i, pattern in enumerate(tools, 1)] + [
            ("결과 정리", "정리|집계|리포트 작성|보고서 작성")
        ]
    linux = r"(?<![a-z])linux(?![a-z])|리눅스"
    shell = r"(?<![a-z])(?:shell|bash|sh)(?![a-z])|셸|쉘"
    cron = r"(?<![a-z])cron(?:tab)?(?![a-z])|크론"
    if re.search(linux, part, re.I) and "배치" in part and re.search("개발|운영", part):
        tools = [p for p in (shell, cron) if re.search(p, part, re.I)]
        if tools and not re.search(r"(?:shell|cron|셸|쉘|크론)\s*등", part, re.I):
            work = []
            if "개발" in part:
                work.append("개발|구현|작성|구축")
            if "운영" in part:
                work.append("운영|유지보수")
            if len(tools) == 2 and re.search(
                r"(?:shell|셸|쉘)\s*(?:및|과|그리고)\s*(?:cron|크론)", part, re.I
            ):
                required = [("셸", shell), ("cron", cron)]
            else:
                required = [("배치 도구", "|".join(tools))]
            return [
                ("Linux", linux),
                *required,
                ("배치", "배치|스케줄|정기 실행|정기실행|batch"),
                ("배치 수행", "|".join(work)),
            ]
    ai = r"(?<![a-z])AI(?![a-z])|인공지능"
    design = r"디자인|(?<![a-z])UI(?![a-z])|화면 설계"
    targets = [
        p
        for p in ("웹|web", r"앱|애플리케이션|(?<![a-z])app(?:lication)?(?![a-z])")
        if re.search(p, part, re.I)
    ]
    if (
        targets
        and re.search(ai, part, re.I)
        and re.search(design, part, re.I)
        and re.search("구현|개발", part)
    ):
        return [
            ("AI 도구", ai + r"|ChatGPT|Claude|Gemini|Copilot|생성형 모델"),
            ("디자인", design),
            ("구현 대상", "|".join(targets)),
            ("구현", "구현|개발|제작"),
        ]
    return []


def check_named_skills(task, entries):
    """Missing concrete evidence calls for review, not automatic rejection."""
    if task["group"] != "required" or task["final"] != "충족":
        return
    part = task["part"]
    names = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9+#]{1,}", part)}
    text = "\n".join(entries[n - 1]["text"] for n in task["ids"]).lower()
    aliases = {
        "ml": "머신러닝",
        "dl": "딥러닝",
        "db": "데이터베이스",
        "llm": "언어 모델",
        "python": "파이썬",
        "tensorflow": "텐서플로우",
        "pytorch": "파이토치",
        "ai": "인공지능",
    }
    found = {
        w
        for w in names
        if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text)
        or (w in aliases and aliases[w] in text)
    }
    if re.search(r"이력서|지원서|제출|명시 필수", part):
        task["flags"].append("지원 서류 직접 확인")
    if re.search(r"API|웹훅", part, re.I) and not found and re.search("등", part):
        task["flags"].append("연동 경험 또는 대체 도구 확인")
    if names and not found:
        task["flags"].append("명시한 기술 또는 대체 역량 확인")
    elif "AND" in task.get("logic", []) and "OR" not in task["logic"] and "EXAMPLE" not in task["logic"]:
        if names - found:
            task["flags"].append("함께 요구한 기술의 근거 확인")


def requirement_kind(part):
    """Classify the requested evidence, independently of applicant seniority."""
    if preparation_only(part):
        return "procedure"
    if re.search(r"학사|석사|학위|졸업|자격증|\d+\s*년", part):
        return "credential"
    if re.search(r"동등|준하는", part):
        return "equivalent"
    past = re.search(r"경험|실적|해\s*본|실무|필수", part)
    if past and re.search(r"리딩|주도|이끈|이끌어\s*본|책임|총괄", part):
        return "ownership"
    if past and re.search(r"설계|구축|운영|배포|출시|만들|만든|개발|구현|수행|적용|실무|모델.{0,40}(?:수정|학습)", part):
        return "delivery"
    if past and re.search(r"활용|사용", part):
        return "usage"
    if re.search(r"기본|기초|지식|이해", part):
        return "knowledge"
    return "capability"


def work_actions(part):
    """Require evidence for the requested role or operating scope, not just participation."""
    if requirement_kind(part) not in ("ownership", "delivery", "equivalent"):
        return []
    actions = []
    if re.search(r"리딩|주도|이끈|이끌어\s*본|총괄", part):
        actions.append(("주도", "리딩|주도|이끌|이끈|총괄|팀장"))
        if re.search(r"프로세스|업무\s*개선", part):
            actions.append(("업무 개선", r"프로세스|업무.{0,16}(?:개선|자동화)"))
    if re.search(r"모델.{0,40}수정.{0,12}학습", part) and not re.search("또는|혹은", part):
        actions.extend([("모델 수정", r"모델.{0,15}(?:수정|변경)|(?:레이어|계층|아키텍처).{0,12}변경"),
                        ("모델 학습", r"모델.{0,20}학습|파인튜닝|fine.tun")])
        if "오픈소스" in part:
            actions.append(("공개 모델", r"오픈\s*소스|공개\s*모델|Hugging\s*Face"))
    if re.search(r"대규모.{0,16}배포", part):
        actions.extend([("규모", r"대규모|대용량|고트래픽"), ("배포", "배포|deploy")])
    if re.search(r"(?:Kubernetes|K8s|쿠버네티스).{0,15}운영", part, re.I):
        platform = r"Kubernetes|K8s|쿠버네티스"
        if re.search("동등|준하는", part):
            platform += r"|OpenShift|컨테이너\s*오케스트레이션"
        actions.extend([("운영 환경", platform), ("운영", "운영|유지보수")])
    return actions


def product_actions(part):
    if (re.search(r"직접.{0,12}(?:만들|만든|개발|구현|제작)", part)
            and re.search("출시", part) and not re.search(r"또는\s*출시|출시\s*예정", part)):
        return [("개발", r"만들|만든|개발|구현|제작"),
                ("출시", r"(?:출시|런칭|론칭|정식\s*배포)(?!\s*(?:예정|계획|준비|하지))")]
    if not re.search("제품|서비스", part) or re.search("또는|혹은|중 하나", part):
        return []
    actions = []
    for label, pattern in (
        ("대상", "제품|서비스"),
        ("고객", "고객|고객사|사용자"),
        ("기술 결정", r"기술적?\s*(?:의사\s*)?결정|기술\s*선정"),
        ("개발", "개발|구현|만들|만든|제작"), ("배포", "배포|출시"), ("운영", "운영"),
        ("책임", r"책임(?!감)|총괄|리딩|주도"),
        ("고객 문제", r"(?:문제|요구사항|불편).{0,12}(?:발견|파악|정의|발굴)"),
        ("다수 고객", r"(?:여러|다수|복수)\s*고객"),
        ("제품화", r"제품화|제품으로\s*발전|서비스로\s*발전|상용화"),
        ("에이전트", r"AI\s*에이전트|AI\s*agent|코딩\s*에이전트"),
        ("품질 검증", r"품질.{0,12}(?:검증|검수|평가|테스트)"),
    ):
        if re.search(pattern, part, re.I):
            actions.append((label, pattern))
    return actions if len(actions) >= 3 and re.search("경험|필수|해 본", part) else []


def check_context(task, entries):
    check_named_skills(task, entries)
    projects = grouped_evidence(task, entries)
    task["experience_ids"] = sorted(projects)
    if task.get("group") in ("duties", "required", "preferred", "additional") and not re.search("또는|중 하나|우대", task["part"]):
        gap = evidence_checks.work_gap(task, projects.values())
        if gap:
            task["work_gap"] = gap
            task["flags"].append(gap)
            task["final"] = "확인 필요"
    actions = linked_actions(task["part"])
    work = tool_work_actions(task["part"]) if task["group"] == "required" else []
    actions.extend(work)
    if task["group"] == "required":
        task["requirement_kind"] = requirement_kind(task["part"])
        product = product_actions(task["part"]) + work_actions(task["part"])
        if product:
            actions = list({**dict(actions), **dict(product)}.items())
    task["same_experience_required"] = bool(actions)
    part = task["part"]
    if task["group"] == "required" and re.fullmatch(
        r"[ㆍ•*\s-]*(?:프로그래밍\s*)?언어\s*개발\s*(?:에\s*)?능숙한\s*(?:자|분)[. ]*", part
    ) and task["final"] == "충족":
        task["flags"].append("대상 개발 언어와 숙련도 확인")
        task["final"] = "확인 필요"
    if task["group"] == "duties" and not task.get("work_gap") and task["final"] != "미충족":
        target = re.search(r"전산\s*시스템|인프라", part)
        if target and "유지보수" in part and not any(target[0] in t for t in projects.values()):
            related = any(re.search(r"시스템|파이프라인", t) and "운영" in t
                          and re.search(r"오류|장애|복구", t) for t in projects.values())
            task["related_operations"] = related
            task["final"] = "부분 충족" if related else "확인 필요"
            task["flags"].append("해당 시스템 구축·유지보수 근거 미확인")
        if "IDC" in part and not any(re.search(r"IDC|데이터\s*센터", t, re.I) for t in projects.values()):
            task["final"] = "확인 필요"
            task["flags"].append("IDC 실무 근거 미확인")
    if task["final"] == "충족":
        texts = [entries[n - 1]["text"] for n in task["ids"]]
        issue = (
            evidence_checks.language(part, texts, projects.values())
            or evidence_checks.retrieval(part, projects.values())
            or evidence_checks.specific_work(part, projects.values(), education=[
                entries[n-1]["text"] for n in task["ids"]
                if any(s["section"] == "education" for s in entries[n-1].get("sources", []))
            ])
        )
        if issue:
            task["final"], reason = issue
            task["flags"].append(reason)
    if task["final"] == "충족" and re.search(r"API|웹훅", part, re.I):
        # A generic tool name in another project does not demonstrate integration.
        if re.search("연동|연결|호출|조회|활용|붙여|붙인", part):
            linked = [
                text
                for text in projects.values()
                if re.search(
                    r"(?:\bAPI|웹훅).{0,45}(?:호출|연동|연결|조회|요청|활용|사용|구현|붙여|붙인)|"
                    r"(?:호출|연동|연결|구현).{0,25}(?:API|웹훅)",
                    text,
                    re.I,
                )
            ]
            alternative = "또는" in part and any(
                re.search(
                    r"(?:워크플로[우]?|workflow|n8n|zapier|make\b).{0,35}(?:자동화|구축|연동|운영|사용|활용)",
                    text,
                    re.I,
                )
                for text in projects.values()
            )
            if not linked and not alternative:
                task["flags"].append("연동 또는 대체 도구 수행 근거 없음")
                task["final"] = "확인 필요"
            elif re.search(r"(?:생성형 AI|LLM)\s*API", part, re.I) and not any(
                re.search(r"(?:생성형 AI|LLM|GPT|Claude|OpenAI|Gemini).{0,24}API", text, re.I)
                for text in linked
            ):
                task["flags"].append("API 사용 대상 확인")
                task["final"] = "부분 충족"
    if not actions:
        return
    if work:
        # A skills heading such as “협업 환경” is not a project activity.
        refs = [i for i in task["ids"] if not entries[i-1].get("sources") or any(
            s["section"] not in ("skills", "qualifications", "training")
            for s in entries[i-1]["sources"])]
        projects = grouped_evidence({"ids": refs}, entries)
    coverage = {
        p: [label for label, pattern in actions if re.search(pattern, text, re.I)]
        for p, text in projects.items()
    }
    task["action_evidence"] = coverage
    task["supporting_experiences"] = [p for p, labels in coverage.items() if len(labels) == len(actions)]
    if not task["supporting_experiences"]:
        union = {label for labels in coverage.values() for label in labels}
        task["flags"].append(
            "서로 다른 경험에 나뉜 근거"
            if len(union) == len(actions)
            else "동일 경험에서 수행한 근거 부족"
        )
        if task["final"] == "충족":
            # A single generic verb or tool mention does not establish partial use.
            partial = bool(union)
            if work:
                labels = {name for name, _ in work}
                partial = any(
                    len(labels.intersection(hits)) >= 2
                    and ("구현 대상" not in labels or {"구현 대상", "디자인"}.intersection(hits))
                    for hits in coverage.values()
                )
            task["final"] = "부분 충족" if partial else "확인 필요"


def triage(task):
    if task.get("preparation"):
        task.update(priority=INFO, review_needed=False, review_reasons=[])
        return
    flags = task["flags"]
    # Provenance, normalization and candidate selection are audit information.
    conflict = task["level"] != task["review_level"]
    reasons = [
        f
        for f in flags
        if f not in {"복수 출처의 수행 범위 대조", "기술 일치 후보 보완", "모델 판정 변경"}
    ]
    if conflict:
        reasons.append("모델 판정 변경")
    if task["final"] == "충족" and not reasons:
        priority = CLEAR
    elif task["group"] == "required":
        priority = REQUIRED
    else:
        priority = INFO
    task["priority"] = priority
    task["review_needed"] = priority == REQUIRED
    task["review_reasons"] = reasons or ([] if priority == CLEAR else [task["final"]])


DEGREES = ("고졸", "전문학사", "학사", "석사", "박사")
DEGREE = re.compile(
    r"(?P<doctor>박사)|(?P<master>석사)|"
    r"(?P<associate>전문학사|전문대|(?:대졸|대학\s*졸업)\s*\(\s*[23]|[23]\s*년제\s*대학)|"
    r"(?P<bachelor>학사|대졸|대학교|대학\s*졸업|4\s*년제\s*대학|4년제\s*졸업)|"
    r"(?P<school>고졸|고교졸업|고등학교)"
)


def degree_level(text):
    # A university name may precede the actual graduate degree.
    if "박사" in text:
        return DEGREES.index("박사")
    if "석사" in text:
        return DEGREES.index("석사")
    match = DEGREE.search(text)
    return (
        ("school", "associate", "bachelor", "master", "doctor").index(match.lastgroup) if match else None
    )


def degree_result(requirement, records):
    minimum = degree_level(requirement)
    if minimum is None or re.search(
        "또는|동등|대체|준하는|상응|이하|미만|제외|초과|자에 한|석박사|석·박사", requirement
    ):
        return "확인 필요"
    levels = []
    pending = False
    for text in records:
        level = degree_level(text)
        if level is None:
            continue
        expected = bool(re.search(r"졸업\s*예정", text))
        if (
            re.search(r"수료|중퇴|휴학|미취득|미졸업|졸업\s*유예|과정\s*중|취득\s*예정", text)
            or ("과정" in text and not re.search("졸업|취득", text))
            or (expected and not re.search(r"예정자?.{0,6}(가능|포함)", requirement))
            or ("재학" in text and not expected)
            or not re.search("졸업|취득|고졸|대졸|학사|석사|박사", text)
        ):
            pending = True
            continue
        levels.append(level)
    if levels and max(levels) >= minimum:
        return "충족"
    return "확인 필요" if pending or not levels else "미충족"


def education_checks(lines, entries):
    records = {
        i: e["text"]
        for i, e in enumerate(entries, 1)
        if any(s["section"] == "education" for s in e["sources"])
    }
    checks = []
    preferred = False
    consumed = set()
    for i, line in enumerate(lines):
        if i in consumed:
            continue
        heading = re.sub("[^가-힣]", "", line)
        if heading in ("우대사항", "우대요건"):
            preferred = True
        if heading in ("자격요건", "지원자격", "필수요건"):
            preferred = False
        # An inline track may put its required degree before a parenthetical preference.
        inline_degree = re.match(r"^[\s•ㆍ*-]*(?:신입|경력)\s*[:：]\s*((?:학사|석사|박사)\s*이상)", line)
        if inline_degree and not preferred and not re.search(r"또는|동등|대체|준하는|우대", line.split("(")[0]):
            degree = degree_result(inline_degree[1], records.values())
            major = "전공" in line.split("(")[0]
            checks.append(dict(line=i+1, lines=[i+1], quote=line, minimum=inline_degree[1][:2],
                               ids=list(records), degree=degree, major_review=major,
                               final="확인 필요" if major and degree == "충족" else degree, group="required"))
            continue
        label = re.match(r"^[\s•▪*-]*(?:최종\s*)?학력\s*[:：]?\s*(.*)", line)
        if not label and not re.match(
            r"^[\s•▪*-]*(?:고졸|전문학사|학사|석사|박사|대졸(?:\s*\([^)]*\))?)"
            r"\s*(?:학위\s*)?(?:이상|필수|소지자|우대|↑)",
            line,
        ):
            continue
        j = i if not label or label[1] else i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if (
            j >= len(lines)
            or not DEGREE.search(lines[j])
            or re.search(r"학력\s*[:：]?\s*무관|졸업\s*증명서", lines[j])
        ):
            continue
        end = j
        while end + 1 < len(lines) and re.fullmatch(
            r"이상|이하|미만|↑|\(?졸업\s*예정자?.{0,6}(?:가능|포함)\)?|.{1,40}전공\s*필수",
            lines[end + 1].strip(),
        ):
            end += 1
        consumed.update(range(i + 1, end + 1))
        quote = " ".join(lines[i : end + 1])
        result = degree_result(quote, records.values())
        major = bool(re.search("전공|학과|계열", re.sub(r"전공\s*무관", "", quote)))
        checks.append(
            dict(
                line=j + 1,
                lines=list(range(i + 1, end + 2)),
                quote=quote,
                minimum=DEGREES[degree_level(quote)],
                ids=list(records),
                degree=result,
                major_review=major,
                final="확인 필요" if major and result == "충족" else result,
                group="preferred" if preferred or "우대" in lines[j] else "required",
            )
        )
    # A structured minimum can be relaxed in the detailed qualifications.
    for row in checks:
        if row["group"] != "required" or row["degree"] != "미충족":
            continue
        for n, text in enumerate(lines, 1):
            if row["minimum"] in text and re.search(
                r"(?:동등|준하는|상응).{0,12}(?:경력|경험|역량)|(?:경력|경험).{0,10}대체", text
            ) and "우대" not in text:
                row.update(final="확인 필요", alternative_line=n)
                break
    return checks


def qualification_tracks(lines):
    """Pair only explicit alternatives inside one qualification section, keeping shared rows."""
    result = {"신입": set(), "경력": set()}
    pending = {"신입": set(), "경력": set()}
    active = None
    section = False
    for n, text in enumerate([*lines, "[공통]"], 1):
        label = text.strip()
        if re.fullmatch(r"\[(신입|경력)\]", label) or (section and label in pending):
            active = label.strip("[]")
            continue
        if section:
            inline = re.match(r"^[•ㆍ*-]?\s*(신입|경력)\s*[:：]\s*(\S.*)", label)
            if inline and not re.search(r"(?:신입|경력)\s*[:：]", inline[2]):
                pending[inline[1]].add(n)
                active = None
                continue
        heading = re.sub("[^가-힣]", "", label)
        start = heading in ("자격요건", "지원자격", "필수요건", "지원요건")
        if (start or re.match(r"\[.+\]|(?:우대사항|담당업무|근무조건|제출서류|\*?\s*공통)", label)
                or heading in ("우대사항", "우대조건", "근무조건", "담당업무", "제출서류", "공통사항")):
            if all(pending.values()):
                for key in result:
                    result[key].update(pending[key])
            pending = {"신입": set(), "경력": set()}
            active = None
            section = start or (section and heading.startswith("공통"))
        elif active and label:
            pending[active].add(n)
    return result


def experienced_track_lines(lines):
    return qualification_tracks(lines)["경력"]


def seniority(lines, entries):
    # Total tenure is an upper bound on related paid experience, never proof of it.
    totals = {
        int(y) * 12 + int(m or 0)
        for e in entries
        if any(s["section"] == "total_experience" for s in e["sources"])
        for y, m in re.findall(r"(\d+)\s*년(?:\s*(\d+)\s*개월)?", e["text"])
    }
    if len(totals) != 1:
        return []
    total = totals.pop()
    checks = []
    separate_track = experienced_track_lines(lines)
    strict_details = {}
    junior_allowed = any(re.search(r"신입\s*(?:또는|지원\s*가능|모집)", s) and "우대" not in s
                         for s in lines)
    preferred = False
    for n, line in enumerate(lines, 1):
        heading = re.sub("[^가-힣]", "", line)
        if heading in ("우대요건", "우대사항"):
            preferred = True
        if heading in ("자격요건", "지원자격", "필수요건", "제출서류"):
            preferred = False
        if preferred or "우대" in line or re.search(r"신입(?!\s*제외)|경력\s*무관", line):
            continue
        match = re.search(r"(?<![\d.])(\d{1,2})\s*(?:년\s*(?:이상|↑|~)|[~∼–-]\s*\d+\s*년)", line)
        if not match:
            continue
        if n < len(lines) and re.search(r"(?:부터|관련|분야의?)\s*$", line) and not re.match(
            r"^\s*[•ㆍ*-]", lines[n]
        ):
            line += " " + lines[n]
        if not ("경력" in line or re.search(r"경험", line)
                or (n > 1 and lines[n - 2].strip() == "경력")):
            continue
        if int(match[1]) * 12 > total:
            amount = int(match[1]) * 12
            summary = re.fullmatch(r"[\s•ㆍ*-]*(?:경력\s*[:：]?)?\s*[\d년\s~∼–↑-]+(?:이상.*)?", line)
            tail = line[match.end():]
            # In "N년 이상의 A 또는 B 경험", both fields share the same minimum.
            field_list = re.match(r"\s*의\s+[^()]*?또는[^()]*?(?:경험|경력)", tail)
            exception = n in separate_track or (junior_allowed and bool(summary)) or bool(
                re.search("준하는|대체|상응|또는.{0,18}(?:역량|학위|가능|신입)", tail)
                or (not field_list and re.search("또는.{0,18}경험", tail))
            )
            # A detailed mandatory requirement overrides a general listing and
            # cannot be waived by an alternative for a different skill.
            if not exception and re.search(r"[가-힣A-Za-z]{2,}\s+경력|경험|경력\s*:", line):
                strict_details[amount] = n
            existing = next((x for x in checks if x["minimum_months"] == amount), None)
            if existing is not None:
                if (existing["line"] in separate_track) == (n in separate_track):
                    if exception or not existing["exception"]:
                        existing.update(exception=exception, line=n)
                elif n not in separate_track:
                    existing.update(exception=exception, line=n)
            else:
                checks.append(
                    {"line": n, "minimum_months": amount, "total_months": total, "exception": exception}
                )
    for row in checks:
        if row["minimum_months"] in strict_details:
            row.update(exception=False, line=strict_details[row["minimum_months"]])
    return checks


def summarize(tasks, skipped, documents, tenure, lines, education=()):
    issues = {}

    def add(priority, n, reason):
        item = issues.setdefault(
            n, {"priority": priority, "line": n, "quote": lines[n - 1], "reasons": []}
        )
        if priority == REQUIRED:
            item["priority"] = REQUIRED
        if reason not in item["reasons"]:
            item["reasons"].append(reason)

    for row in tasks.values():
        triage(row)
        for reason in row["review_reasons"]:
            add(row["priority"], row["line"], reason)
    for row in skipped:
        if row["group"] == "notice":
            add(INFO, row["line"], "근무 조건 확인")
        else:
            add(REQUIRED if row["group"] == "required" else INFO, row["line"], "추출 누락")
    followup = {
        n
        for n, line in enumerate(lines, 1)
        if re.search(r"서류(?:전형)?\s*통과\s*후.*사전\s*과제", line)
    }
    followup.update(
        {n + 1 for n in followup if n < len(lines) and re.search(r"면접\s*전\s*제출", lines[n])}
    )
    for n in sorted(set(documents["explicit"] + documents["needs_review"]) | followup):
        if n in followup:
            add(INFO, n, "서류 통과 후 사전과제")
            continue
        if n in documents["explicit"]:
            add(REQUIRED, n, "필수 서류 준비 여부")
            continue
        stage = next(
            (
                v
                for v in reversed(lines[:n])
                if re.search(r"면접 시|최종 채용 시|합격 후|지원 시|제출서류", v)
            ),
            "",
        )
        later = bool(re.search("면접 시|최종 채용 시|합격 후", stage))
        add(INFO if later else REQUIRED, n, "후속 단계 서류" if later else "제출 조건 확인")
    for row in education:
        if row["final"] != "충족":
            priority = REQUIRED if row["group"] == "required" else INFO
            add(
                priority,
                row["line"],
                "학력 대체 경력 확인" if "alternative_line" in row else
                "학력 " + row["degree"] + (" · 전공 확인" if row["major_review"] else ""),
            )
    for row in tenure:
        add(
            REQUIRED,
            row["line"],
            "경력 하한 초과 요구 · 대체 조건 확인"
            if row["exception"]
            else "총 경력이 요구 하한보다 짧음",
        )
    return {key: [row for row in issues.values() if row["priority"] == key] for key in (REQUIRED, INFO)}


def preparation_only(text):
    """An application step does not establish an applicant's previous experience."""
    return bool(re.search(r"포트폴리오|이력서|자기소개서|경력기술서", text)
                and re.search(r"제출|첨부|발표", text)
                and not re.search(r"경험|경력\s*\d|경력자|보유|자격증|전공|프로젝트\s*수행|역량|가능자", text))


def programming_alternative(row, entries, selected):
    """A language project can prove basic programming only on an explicit OR branch."""
    if not re.fullmatch(
            r"[•ㆍ*\s-]*[A-Za-z][A-Za-z0-9+#]*\s*(?:또는|혹은|이나)\s*(?:일반\s*)?프로그래밍"
            r"(?:\s*언어)?의?\s*(?:기본|기초)(?:\s*(?:개념|지식))?(?:을?\s*이해(?:하시는 분|하는 분)?)?[. ]*",
            row["part"]):
        return
    for ref, entry in enumerate(entries, 1):
        if not any(s["section"] in ("experience", "projects") for s in entry.get("sources", [])):
            continue
        for span in entry["spans"]:
            text = entry["text"][span["start"]:span["end"]]
            match = re.search(r"(?<![a-z])(?:python|파이썬|java(?:script)?|typescript|C\+\+|C#|kotlin|ruby|rust)"
                              r"(?![a-z])(?:으로|로|을 활용|를 활용| 기반|\s)[^.\n]{0,45}?"
                              r"(?:개발|구현|제작|자동화|코드 작성|스크립트 작성)", text, re.I)
            if not match or re.search(r"예정|계획|학습 중|하지 않|한 적 없|경험 없", text[match.start():match.end()+8]):
                continue
            row.update(ids=[ref], final="충족", experience_ids=[span["experience"]],
                       programming_evidence=match[0])
            row["flags"] = [f for f in row["flags"] if f not in
                            ("근거 없음", "모델 검토 보류", "기술 근거 미확인", "필수 기술 근거 미확인")]
            selected[ref] = entry
            return


def check_major(row, entries, selected):
    """Use school records for a standalone major, without asserting field equivalence."""
    part = row["part"]
    if not re.search(r"전공|학과", part) or re.search(
            r"또는|혹은|무관|관계없이|경험|경력|자격증|보유|복수전공|석사|학사|박사|학위", part):
        return
    records = {i: e for i, e in enumerate(entries, 1) if "학과" in e["text"]
               and any(s["section"] == "education" for s in e.get("sources", ()))}
    if not records:
        return
    selected.update(records)
    row.update(ids=list(records), experience_ids=[])
    explicit = any(major in part or (major.endswith("공학") and "공학계열" in part)
                   for e in records.values()
                   for major in re.findall(r"([가-힣]{2,}학)과", e["text"]))
    if not explicit and row["final"] == "충족":
        row["final"] = "확인 필요"
    if not explicit:
        row["flags"].append("졸업 전공과 모집 분야의 관련성 직접 확인")


def related_junior_work(tasks, entries, selected):
    """Surface transferable work for review, without certifying the target environment."""
    for row in tasks.values():
        if row["group"] != "duties" or row.get("work_gap") or row["final"] == "미충족":
            continue
        for target, subject, action, reason in (
            (r"관리\s*프로그램\s*(?:개선|유지보수)", r"수집\s*(?:시스템|파이프라인)",
             r"개선|추가|연동|복구", "기존 시스템 개선 경험 · 해당 업무 도메인 확인"),
            (r"서비스\s*기술\s*지원|백엔드\s*개발.{0,8}유지보수",
             r"시스템|파이프라인", r"(?:오류|장애).{0,80}(?:대응|복구|수정|원인)",
             "시스템 오류 대응 경험 · 해당 서비스 개발·지원 범위 확인"),
            (r"소프트웨어.{0,10}테스트",
             r"배포본|코드", r"누락.{0,20}검사|자동\s*테스트", "배포본 검사 경험 · 요구하는 테스트 방식 확인"),
        ):
            if not re.search(target, row["part"]):
                continue
            for i, entry in enumerate(entries, 1):
                if not any(s["section"] in ("experience", "projects") for s in entry["sources"]):
                    continue
                projects = grouped_evidence({"ids": [i]}, entries)
                matching = [key for key, t in projects.items() if re.search(subject, t) and re.search(action, t)]
                if not matching:
                    continue
                if row["final"] == "충족" and any(re.search(target, entries[n-1]["text"]) for n in row["ids"]):
                    break
                selected[i] = entry
                row.update(ids=[i], experience_ids=sorted(matching), final="부분 충족", related_work=reason)
                row["flags"] = [flag for flag in row["flags"] if flag != "근거 없음"] + [reason]
                break


def review_capabilities(tasks, lines, entries, selected):
    """Separate evidence for a related skill from proof of the exact qualification."""
    for row in tasks.values():
        if row["group"] != "required":
            continue
        part = row["part"]
        if re.search(r"병역\s*(?:필|이행)|해외\s*여행.{0,8}결격", part) and not re.search(
                r"경력|기술|실무|자격증|경험|[0-9]년|전공|학위|운전", part):
            if row["final"] in ("확인 필요", "부분 충족"):
                row["personal_check"] = True
                row["flags"].append("병역·해외여행 등 개인 조건 직접 확인")
        if row["final"] != "충족" and "프로그래밍" in part and part.strip() == row.get("quote", part).strip():
            programming_alternative(row, entries, selected)
        soft_skill = re.search(r"주도|이끌|리딩|협업", part) and not re.search(r"[A-Za-z]{2,}", part)
        learning = (re.search(r"기초|기본", part) and re.search(r"습득|학습", part)
                    and row["final"] == "부분 충족" and row.get("experience_ids"))
        if (re.search(r"서버\s*(?:[·,]|및)\s*네트워크\s*(?:기초|기본)", part)
                and not all(any(term in entries[i-1]["text"] for i in row["ids"])
                            for term in ("서버", "네트워크"))):
            learning = False
            if row["final"] == "충족":
                row["final"] = "확인 필요"
            row["missing_knowledge"] = "서버·네트워크"
            row["flags"].append("향후 학습과 별개로 서버·네트워크 기초 확인")
        interest = re.fullmatch(r"[^,·/]+에\s*관심이\s*(?:있는|있으신|많은)\s*분", part.strip(" -•ㆍ*."))
        if (interest and not re.search(
                r"경험|필수|경력|이상|기초|보유|지식|능력|가능|능숙|자격증|이해|할 수|실적|이수", part)
                and (not re.search("활용|사용", part) or re.search(r"성과에\s*관심", part))):
            row["personal_check"] = True
            row["final"] = "확인 필요"
            row["flags"].append("지원자 관심 여부 직접 확인")
        if (re.fullmatch(r"(?:생성형\s*)?AI\s*(?:서비스|도구)를?\s*(?:적극적으로\s*)?"
                         r"(?:활용|사용)하고\s*새로운\s*기술에\s*관심이\s*(?:많은|있는|있으신)\s*분",
                         part.strip(" -•ㆍ*."))
                and row["final"] != "미충족"):
            refs = [i for i, e in enumerate(entries, 1)
                    if e.get("spans") and any(s["section"] in ("projects", "experience") for s in e.get("sources", []))
                    and re.search(r"Codex|Ollama|ChatGPT|Claude|Gemini", e["text"], re.I)
                    and re.search("활용|사용|설계|실행|검수|적용", e["text"])
                    and not re.search(r"사용하지|경험\s*없|도입\s*예정", e["text"])][:2]
            if refs:
                selected.update({i: entries[i-1] for i in refs})
                row.update(ids=refs, final="부분 충족", personal_check=True)
                row["experience_ids"] = sorted(grouped_evidence(row, entries))
                row["flags"].append("AI 도구 활용 근거 확인 · 신기술 관심 여부 직접 확인")
        if ((soft_skill or learning) and re.search(r"할 수 있|하실 수 있|갈 수 있|가실 수 있|가능하", part)
                and not re.search(r"해\s*본|경험|경력|실적|필수|이상|자격증|구축|개발", part)):
            row["capability"] = True
            if row["final"] != "충족":
                row["flags"].append("수행 역량 확인 · 과거 동일 업무 경력 요구 없음")
        if re.search(r"강화\s*학습", part) and re.search("기본|기초|이해", part) and not re.search("또는|중 하나", part) and not any(
                re.search(r"강화\s*학습|reinforcement learning", e["text"], re.I) for e in entries):
            if row["final"] == "충족":
                row["final"] = "부분 충족" if re.search("머신러닝|딥러닝", part) else "확인 필요"
            row["missing_knowledge"] = "강화학습"
            row["flags"].append("강화학습 기초 지식 확인")
        if (re.search(r"REST(?:ful)?(?:\s*API)?(?![a-z])", part, re.I) and re.search("활용|사용|호출|기초|기본|이해", part)
                and not re.search("개발|설계|구축|경험|구현|필수", part)):
            cited = [entries[n-1]["text"] for n in row["ids"]]
            if not any(re.search(r"REST(?:ful)?(?:\s*API)?(?![a-z])", text, re.I) for text in cited):
                related = [i for i, entry in enumerate(entries, 1)
                           if re.search(r"API.{0,25}(조회|호출|요청)", entry["text"], re.I)]
                if row["final"] == "충족":
                    row["final"] = "부분 충족" if related else "확인 필요"
                if related:
                    row["api_usage_refs"] = related
                    selected.update({i: entries[i-1] for i in related})
                row["flags"].append("API 호출 방식과 REST 연동 여부 확인")
        # Bullet continuations may contain the qualification but omit the list of majors.
        n = row["line"]
        if n > 1 and re.search(r"관련 분야의? 학사.*또는.*준하는", part):
            majors = lines[n-2]
            for i, entry in enumerate(entries, 1):
                if not any(s["section"] == "education" for s in entry["sources"]):
                    continue
                if any(major in entry["text"] for major in re.findall(r"[가-힣]{2,}공학", majors)):
                    row["major_ref"] = i
                    row["major_line"] = n-1
                    selected[i] = entry
                    break


def equivalent_development(mandatory):
    """Permit review of an explicit equivalent-skill route, never infer years worked."""
    alternatives = [r for r in mandatory if r.get("experience_ids") and re.search(
        r"(?:소프트웨어|SW)\s*개발\s*경력.*또는.{0,15}(준하는|동등).{0,10}역량", r["part"], re.I)]
    if not alternatives:
        return False
    supported = [r for r in mandatory if r["final"] == "충족" and r.get("experience_ids")]
    if not any(re.search("프로그래밍|코딩|개발 능력", r["part"]) for r in supported):
        return False
    return all(r in alternatives or (r["final"] == "충족" and r["ids"])
               or (r.get("api_usage_refs") and r["final"] == "부분 충족"
                   and re.search("활용|호출|사용", r["part"]) and not re.search("이해|기초|기본", r["part"]))
               for r in mandatory)


def entry_allowed(lines):
    if any(re.search(r"신입\s*(?:제외|불가|지원\s*불가)", s) for s in lines):
        return False
    return any(re.search(r"경력\s*무관|신입(?!\s*(?:교육|연수|우대|사원\s*교육))", s)
               and not re.search(r"우대|급여|연봉|인턴십 안내", s) for s in lines)


def review_entry_requirements(tasks, lines, entries, *, junior=None):
    """Identify junior tracks, troubleshooting evidence and training checks."""
    if junior is None:
        junior = entry_allowed(lines)
    for row in tasks.values():
        if junior and row["group"] == "preferred" and row["final"] == "충족":
            row["verified_certificate"] = any(
                any(s["section"] == "qualifications" for s in entries[i-1].get("sources", []))
                and re.search(r"기사|자격", entries[i-1]["text"])
                and re.split(r"\d{4}|최종합격", entries[i-1]["text"])[0].strip() in row["part"]
                for i in row["ids"])
        if junior and row["group"] == "required" and "line" in row:
            n = row["line"]
            for start in (n-1, n):
                if 0 < start < len(lines) and re.fullmatch(
                        r"[\s•ㆍ*-]*(?:경력\s*[:：]\s*)?신입\s*(?:또는|및|/)\s*경력\s*\(\d+\s*년\s*(?:미만|이하)\)",
                        lines[start-1] + " " + lines[start]):
                    row["junior_track"] = True
        if junior and row["group"] == "duties" and re.search(
                r"장애\s*(?:처리|분석|대응)|트러블슈팅|trouble\s*shooting|운영\s*및\s*유지보수", row["part"], re.I):
            refs = [n for n in row["ids"] if re.search(
                r"(?:장애|오류).{0,80}(?:분석|대응|복구|수정)", entries[n-1]["text"])]
            if refs and row.get("experience_ids"):
                row["troubleshooting_refs"] = refs
    for row in tasks.values():
        if row["group"] != "required" or row["final"] == "충족":
            continue
        part = row["part"]
        if re.search(r"교육.*이수자|이수\s*필수", part):
            row["training_check"] = True
            row["flags"].append("지원 전 교육 이수 여부 확인")
            continue


def entry_review_supported(mandatory, tasks, education, queue):
    """Surface qualified beginners for human review without changing any evidence grade."""
    if any("추출 누락" in row.get("reasons", []) for row in queue[REQUIRED] if isinstance(row, dict)):
        return False
    duties = [t for t in tasks.values() if t["group"] == "duties" and not t.get("section_label")]
    if not duties:
        return False
    verified_degree = any(r["group"] == "required" and r["final"] == "충족" for r in education)
    supported = []
    alternative = False
    for row in mandatory:
        part = row["part"].strip(" -•ㆍ*")
        if open_qualification(part) or re.fullmatch(r"경력\s*\(연수\s*무관\)", part):
            continue
        if row.get("junior_track"):
            continue
        if (verified_degree and re.search(r"학과\s*우대\s*\)?$", row.get("quote", ""))
                and "학과" in part and "필수" not in row["quote"] and row["final"] == "확인 필요"):
            continue
        if verified_degree and re.fullmatch(
                r"(?:\d{2,4}년도?\s*졸업\s*(?:및|또는)\s*)?\d{2,4}년도?\s*졸업\s*예정자?\s*(?:지원\s*)?가능", part):
            continue
        if re.fullmatch(r"(?:경력(?:사항)?\s*[:：]\s*)?(?:신입|경력\s*무관(?:\s*\(신입\s*(?:지원\s*가능|포함)\))?)", part):
            continue
        if re.fullmatch(
                r"(?:경력\s*[:：]\s*)?신입\s*(?:[/·,]|및|또는)\s*경력직?\s*\(?\s*(?:경력\s*)?"
                r"(?:연수\s*무관|\d+\s*년\s*(?:이상\s*~\s*\d+\s*년\s*)?(?:이상|이하|이내|미만))"
                r"(?:,\s*[가-힣 ~]+급\s*팀원)?\)?", part):
            continue
        if re.fullmatch(r"고용형태\s*[:：]\s*정규직(?:\s*\(수습[^)]*\))?", part):
            continue
        if row["final"] != "미충족" and (row.get("personal_check") or row.get("capability")):
            continue
        if row["final"] == "충족" and row["ids"]:
            supported.append(row)
        elif verified_degree and row.get("major_ref") and row["final"] != "미충족":
            alternative = True
        elif (verified_degree and re.match(r"신입\s*[:：]\s*학사\s*또는\s*석사", part)
              and row.get("experience_ids") and row.get("review_level") == "충족"
              and not re.search(r"\d+\s*년|필수|자격증", part)):
            # The compound line remains unverified. Only consider it for manual review.
            alternative = True
        elif (row["final"] == "부분 충족" and row.get("experience_ids")
              and re.search(r"문제.{0,12}해결|협업|의사소통", part)
              and not re.search(r"필수|경력|경험|자격증|\d+\s*년", part)):
            continue
        elif (verified_degree and re.search(r"관련\s*전공.*또는.*준하는\s*경력", part)
              and row["final"] != "미충족"):
            alternative = True
        else:
            return False
    if not supported:
        return False
    if alternative:
        return any(t.get("experience_ids") and re.search(r"개발|연구|분석|구축|프로젝트|직접 수행", t["part"]) for t in supported)
    if any(t.get("experience_ids") and re.search(r"직접.{0,16}경험|개발 경험|운영 경험", t["part"])
           for t in supported):
        return True
    if any(re.search(r"자격증|기사|교육.*이수", t["part"]) for t in supported):
        return True
    if verified_degree and any(t.get("troubleshooting_refs") for t in duties):
        return True
    if verified_degree and any(t.get("related_work") for t in duties) and all(
            re.search("졸업|학력|학사|대졸", t["part"]) for t in supported):
        return True
    # A verified preference can support a review after all mandatory checks passed.
    if (verified_degree and any(re.search(r"신입\s*(?:[/·,]|및|또는)\s*경력", r["part"]) for r in mandatory)
            and any(t["group"] == "preferred" and t.get("verified_certificate") for t in tasks.values())):
        return True
    if (verified_degree and any(t.get("personal_check") and "관심" in t["part"] for t in mandatory)
            and any(t.get("related_operations") or t.get("related_work") for t in duties)):
        return True
    return any(t["final"] == "충족" and t.get("experience_ids") and not t.get("work_gap")
               and re.search(r"검수|정합성|분석|개발|구축|자동화|전처리|적재|수집|오류|설계|테스트|트러블슈팅", t["part"])
               for t in duties)


def fails_minimum(tenure, education):
    return (any(row["group"] == "required" and row["final"] == "미충족" for row in education)
            or any(not row["exception"] for row in tenure))


def open_qualification(text):
    return bool(re.fullmatch(
        r"모집분야[:：]신입|(?:경력(?:사항)?[:：]?)?(?:신입(?:지원가능|가능)?(?:[/·,]|및|또는)?(?:경력(?:직)?(?:\([년연]수무관\))?)?|"
        r"경력무관(?:\(신입(?:지원가능|포함)\))?)|학력[:：]?무관(?:,?졸업예정자지원가능)?|별도필수요건없음",
        re.sub(r"\s", "", text).strip("•ㆍ*-.")))


def application_opinion(model_opinion, tasks, tenure, queue, education=(), *, entry_allowed=False,
                        related_duty=None, source_complete=None):
    if fails_minimum(tenure, education):
        return "비추천"
    duties = [t for t in tasks.values() if t["group"] == "duties" and not t.get("section_label")]
    if duties and all(t.get("work_gap") and t.get("work_scope") for t in duties) and any(
            t.get("work_scope") == "영상 제작" for t in duties):
        return "보류"
    mandatory = [row for row in tasks.values() if row["group"] == "required"]
    complete = not any("추출 누락" in r.get("reasons", []) for r in queue.get(REQUIRED, [])
                       if isinstance(r, dict))
    if all(open_qualification(r["part"]) for r in mandatory):
        if (source_complete is False or not complete or tenure
                or any(r["group"] == "required" and r["final"] != "충족" for r in education)):
            return "보류"
        if source_complete and related_duty:
            return "검토 후 지원"
        if mandatory:
            return "보류"
    if (not mandatory and entry_allowed and complete and not tenure
            and any(t.get("table_column") == "additional" for t in tasks.values())
            and any(t.get("table_column") == "preferred" and t["final"] == "충족" and t["ids"]
                    for t in tasks.values())
            and any(t.get("table_column") == "duties" and t["final"] == "충족"
                    and t.get("experience_ids") and not t.get("work_gap") for t in tasks.values())):
        return "검토 후 지원"
    if not mandatory and source_complete:
        return "보류"
    if (complete and not tenure and equivalent_development(mandatory)
            and any(t["group"] == "duties" and t.get("experience_ids") and t["final"] == "충족"
                    for t in tasks.values())
            and not any(t["final"] == "미충족" or t.get("missing_required_domain") or t.get("missing_required_skill")
                        or t.get("missing_knowledge") or t.get("work_gap") or t.get("training_check") for t in mandatory)):
        return "검토 후 지원"
    if (model_opinion in ("보류", "비추천") and not entry_allowed and not tenure and complete and source_complete is not False
            and any(re.fullmatch(r"경력\s*\(연수\s*무관\)", r["part"].strip(" -•ㆍ*")) for r in mandatory)
            and all(not r.get("work_gap") and not r.get("missing_required_skill")
                    and not r.get("missing_required_domain") and not r.get("missing_knowledge")
                    and not r.get("training_check") for r in mandatory)
            and any(r.get("experience_ids") and r["final"] == "충족"
                    and not re.search("경력|학력|연수", r["part"]) for r in mandatory)
            and entry_review_supported(mandatory, tasks, education, queue)):
        return "검토 후 지원"
    if model_opinion == "비추천":
        # A career-only route is not itself a rejection of a candidate with work history.
        if not entry_allowed and any(row.get("experience_ids") and row["final"] == "충족"
                                     for row in mandatory):
            return "보류"
        return model_opinion
    if model_opinion == "보류" and not entry_allowed:
        return "보류"
    if any(row.get("training_check") or row.get("missing_required_domain")
           or row.get("missing_required_skill") or row.get("missing_knowledge") for row in mandatory):
        return "보류"
    scoped = [r for r in tasks.values() if r.get("work_scope") and r["group"] == "duties"]
    if (not entry_allowed and scoped and all(r.get("work_gap") for r in scoped)
            and not any(r["group"] == "duties" and r["final"] == "충족"
                        and not r.get("work_gap") and r.get("experience_ids") for r in tasks.values())):
        return "보류"
    if any(r.get("work_gap") and r.get("work_scope") for r in mandatory):
        return "보류"
    for row in mandatory:
        kind = row.get("requirement_kind") or requirement_kind(row["part"])
        if row["final"] != "충족" and (
            kind in ("usage", "delivery", "ownership", "equivalent")
            or (not row.get("capability") and (kind == "knowledge" or row.get("tool_groups")
                or re.search(r"(?i)(?<![a-z])(?:git|sql|api|python|java|abap|docker|linux)(?![a-z])", row["part"])))
            or (row.get("same_experience_required") and not row.get("supporting_experiences"))
        ):
            return "보류"
    if not mandatory or all(row["final"] in ("확인 필요", "유사 경험") for row in mandatory):
        return "보류"
    if model_opinion == "보류":
        if tenure or not entry_review_supported(mandatory, tasks, education, queue):
            return "보류"
        return "검토 후 지원"
    return "검토 후 지원" if queue[REQUIRED] else model_opinion
