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


def check_context(task, entries):
    check_named_skills(task, entries)
    projects = grouped_evidence(task, entries)
    task["experience_ids"] = sorted(projects)
    actions = linked_actions(task["part"])
    work = tool_work_actions(task["part"]) if task["group"] == "required" else []
    actions.extend(work)
    task["same_experience_required"] = bool(actions)
    part = task["part"]
    if task["final"] == "충족":
        texts = [entries[n - 1]["text"] for n in task["ids"]]
        issue = (
            evidence_checks.language(part, texts, projects.values())
            or evidence_checks.retrieval(part, projects.values())
            or evidence_checks.specific_work(part, projects.values())
        )
        if issue:
            task["final"], reason = issue
            task["flags"].append(reason)
    if task["final"] == "충족" and re.search(r"API|웹훅", part, re.I):
        # A generic tool name in another project does not demonstrate integration.
        if re.search("연동|연결|호출|조회|활용", part):
            linked = [
                text
                for text in projects.values()
                if re.search(
                    r"(?:\bAPI|웹훅).{0,45}(?:호출|연동|연결|조회|요청|활용|사용|구현)|"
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
    r"(?P<associate>전문학사|전문대|대졸\s*\(\s*[23]|[23]\s*년제\s*대학)|"
    r"(?P<bachelor>학사|대졸|대학교|대학\s*졸업|4\s*년제\s*대학|4년제\s*졸업)|"
    r"(?P<school>고졸|고등학교)"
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
        "또는|동등|대체|이하|미만|제외|초과|자에 한|석박사|석·박사", requirement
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
    return checks


def experienced_track_lines(lines):
    """Only a separate entry-level track in the same section relaxes a tenure gate."""
    result, pending = set(), set()
    junior = senior = False
    for n, line in enumerate(lines, 1):
        label = line.strip()
        if label in ("[신입]", "[경력]"):
            senior = label == "[경력]"
            junior |= not senior
        elif re.match(
            r"\[.+\]|(?:자격요건|지원자격|필수요건|우대사항|담당업무|근무조건|제출서류|\*?\s*공통)",
            label,
        ):
            if junior:
                result.update(pending)
            pending.clear()
            junior = senior = False
        elif senior:
            pending.add(n)
    if junior:
        result.update(pending)
    return result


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
    preferred = False
    for n, line in enumerate(lines, 1):
        heading = re.sub("[^가-힣]", "", line)
        if heading in ("우대요건", "우대사항"):
            preferred = True
        if heading in ("자격요건", "지원자격", "필수요건", "제출서류"):
            preferred = False
        if preferred or "우대" in line or "신입" in line or "무관" in line:
            continue
        match = re.search(r"(\d+)\s*년\s*(?:이상|↑|~)", line)
        if not match or not ("경력" in line or (n > 1 and lines[n - 2].strip() == "경력")):
            continue
        if int(match[1]) * 12 > total:
            amount = int(match[1]) * 12
            exception = n in separate_track or bool(
                re.search(
                    "준하는|대체|상응|또는.{0,18}(?:경험|역량|학위|가능|신입)", line[match.end() :]
                )
            )
            existing = next((x for x in checks if x["minimum_months"] == amount), None)
            if existing is not None:
                if (existing["line"] in separate_track) == (n in separate_track):
                    existing["exception"] |= exception
                    existing["line"] = n
                elif n not in separate_track:
                    existing.update(exception=exception, line=n)
            else:
                checks.append(
                    {"line": n, "minimum_months": amount, "total_months": total, "exception": exception}
                )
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


def application_opinion(model_opinion, tasks, tenure, queue):
    if any(not row["exception"] for row in tenure):
        return "비추천"
    if model_opinion != "지원":
        return model_opinion
    mandatory = [row for row in tasks.values() if row["group"] == "required"]
    if not mandatory or all(row["final"] in ("확인 필요", "유사 경험") for row in mandatory):
        return "보류"
    return "검토 후 지원" if queue[REQUIRED] else model_opinion
