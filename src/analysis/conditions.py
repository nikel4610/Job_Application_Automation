"""Match job conditions to source lines and assess only cited evidence."""

import re

from . import review_policy as policy

GROUPS = ("required", "preferred", "additional")
UNKNOWN = "확인 필요"


def lookup(items, index):
    if type(index) is not int or not 1 <= index <= len(items):
        raise ValueError("Invalid source reference")
    return items[index - 1]


def terms(text):
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9+#]*|[가-힣]{2,}", normalize(text))
    stop = {"경험", "활용", "관련", "이상", "있는", "또는", "위한", "통한", "등의", "기반", "대한"}
    words = {
        re.sub(r"(.{2,}?)(?:으로|에서|하고|하여|하는|을|를|에|와|과|의|이|로)$", r"\1", s)
        for s in tokens
    }
    return {s.lower() for s in words - stop if len(s) > 1}


# Normalize only equivalent terms. A product name is not proof of its use.
ALIASES = {
    "딥러닝": "dl",
    "머신러닝": "ml",
    "파이썬": "python",
    "텐서플로우": "tensorflow",
    "파이토치": "pytorch",
    "데이터베이스": "db",
    "리눅스": "linux",
    "쿠버네티스": "kubernetes",
    "언리얼 엔진": "unreal engine",
    "자바스크립트": "javascript",
}
TECH = re.compile(
    r"(?<![a-z0-9])(?:google apps script|javascript|python|sql|pytorch|tensorflow|"
    r"mongodb|spring boot|webflux|express\.js|kotlin|uipath|abap|sparql|active directory|ci/cd|iac|kgcp|linux|kubernetes|mcp|react|flutter|tcp/ip|udp|java|jax|pyspark|spark|hadoop|airflow|unreal engine|엑셀|포토샵|ppt|c\+\+|c#|typescript|api|n8n|zapier|make|power bi|웹훅)(?![a-z0-9])",
    re.I,
)


def normalize(text):
    text = re.sub(r"\bdeep learning\b", "dl", text, flags=re.I)
    text = re.sub(r"\bmachine learning\b", "ml", text, flags=re.I)
    for phrase, token in ALIASES.items():
        text = text.replace(phrase, token)
    return text.lower()


def contains_term(word, text):
    word, text = normalize(word), normalize(text)
    if word.isascii():
        return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text) is not None
    return word in text


def skill_evidence(word, text, part):
    if word.lower() == "sql" and re.search("기본|기초", part):
        if re.search(r"MySQL.{0,30}(?:조회|적재)|(?:조회|적재).{0,30}MySQL", text, re.I):
            return True
    return contains_term(word, text)


def requirement(part):
    text = normalize(part)
    relations = []
    choice = re.search(r"또는|혹은|\bor\b|이나\s|중\s*(?:1|한)\s*(?:개|가지)?\s*이상", text)
    if choice:
        relations.append("OR")
    if re.search(r"\s및\s|하고\s|필수\).+필수\)|동시에|모두", text):
        relations.append("AND")
    if re.search(r"\s등|예시|예를 들어", text):
        relations.append("EXAMPLE")
    bounds = [
        (int(n) * (12 if unit == "년" else 1), op)
        for n, unit, op in re.findall(r"(\d+)\s*(년|개월)\s*(이상|이하|초과|미만)", text)
    ]
    if bounds:
        relations.append("DURATION")
    # Keep example lists separate from required alternatives and shared qualifiers.
    groups = []
    for clause in re.split(r"\s+및\s+|하고\s+", text):
        required = re.findall(r"([a-z0-9+#]+)\s*\(필수\)", clause)
        if required:
            groups.extend([[skill] for skill in required])
            continue
        if " 등" in clause:
            # An open-ended example branch is not a closed list of required tools.
            continue
        tech = list(dict.fromkeys(TECH.findall(clause)))
        if tech:
            groups.extend(
                [tech] if re.search(r"또는|혹은|\bor\b|이나\s|중\s*(?:1|한)|·", clause) else [[t] for t in tech]
            )
    return {"logic": relations or ["SINGLE"], "tool_groups": groups, "months": bounds}


def duration_issue(bounds, texts, part):
    if not bounds:
        return None
    # Never add overlapping roles or infer relevant duration from total tenure.
    totals = {
        int(y) * 12 + int(m or 0)
        for s in texts
        for y, m in re.findall(r"(?:경력\s*총|총\s*경력)\s*(\d+)년(?:\s*(\d+)개월)?", s)
    }
    if len(totals) != 1 or not re.search(r"총\s*경력|경력\s*총|전체\s*경력", part):
        return "해당 분야 경력 기간 확인 필요"
    months = totals.pop()
    if not all(
        {"이상": months >= n, "이하": months <= n, "초과": months > n, "미만": months < n}[op]
        for n, op in bounds
    ):
        return "총 경력 기간 기준 미충족"
    return None


def assess(task, text, level):
    """Gate absent evidence and concrete conflicts; word counts never set a grade."""
    part = task["part"]
    rule = task if "tool_groups" in task else requirement(part)
    flags = task.setdefault("flags", [])
    if not text:
        flags.append("근거 없음")
        return UNKNOWN
    if level == UNKNOWN:
        flags.append("모델 검토 보류")
        return UNKNOWN
    issue = duration_issue(rule["months"], text.splitlines(), part)
    if issue:
        flags.append(issue)
        return UNKNOWN
    # Qualifications mentioning a specific artifact need evidence of that artifact.
    if level == "충족" and re.search(r"기능사|기사|자격증|자격\d*급", part):
        names = re.findall(r"[가-힣]+(?:기능사|기사)|[A-Z]{2,}D", part)
        if re.search(r"\bAWS Certified\b", part, re.I) and not any(
            re.search(r"\bAWS Certified[ \t]+[A-Za-z]+", line, re.I)
            and not re.search(r"준비|수강|교육|미취득|미보유|예정|공부", line)
            for line in text.splitlines()
        ):
            flags.append("동일 자격 확인 필요")
            return UNKNOWN
        if names and not any(name in text for name in names):
            flags.append("동일 자격 확인 필요")
            return UNKNOWN
    if level == "충족" and "EXAMPLE" in rule.get("logic", []):
        # Open examples permit alternatives but do not establish proficiency.
        examples = TECH.findall(normalize(part.split(" 등", 1)[0]))
        if len(examples) >= 2 and not any(contains_term(w, text) for w in examples):
            flags.append("예시 기술 또는 동등한 역량 확인")
            return UNKNOWN
    if level == "충족":
        for concept, pattern in (
            ("비용", "비용|요금|예산|과금"),
            ("승인 기준", "승인|결재"),
            ("클라우드", "클라우드|azure|aws|gcp|cloud"),
            ("트래킹", "트래킹|추적|tracking"),
            ("메신저", "메신저|slack|카카오톡"),
            ("대시보드", "대시보드|dashboard"),
        ):
            if concept in part and not re.search(pattern, text, re.I):
                flags.append(f"{concept} 관련 근거 확인 필요")
                return "부분 충족" if terms(part) & terms(text) else UNKNOWN
    if level == "충족" and "LLM" in part:
        if "애플리케이션 개발" in part or "구축 및 운영" in part:
            # Do not attach actions from another project in the same summary.
            clauses = [
                c
                for c in re.split(r"\n|[.!?]\s+|\s+-\s+", text)
                if re.search(r"LLM|Ollama|언어 모델", c, re.I)
            ]
            if "구축 및 운영" in part:
                proved = any(
                    re.search("구축|배포|설치", c) and re.search("운영|서빙", c) for c in clauses
                )
            else:
                proved = any(
                    re.search("애플리케이션|앱|서비스", c) and re.search("개발|구현", c) for c in clauses
                )
            if not proved:
                flags.append("모델 사용과 구축·개발 구분")
                return "부분 충족" if clauses else UNKNOWN
    if level == "충족" and "설계" in part and re.search(r"DB|데이터베이스|스키마", part, re.I):
        if not any(
            re.search(r"(?:DB|데이터베이스|스키마|테이블).{0,18}설계|설계.{0,18}(?:DB|스키마)", s, re.I)
            for s in text.splitlines()
        ):
            flags.append("DB 사용과 설계 경험 구분")
            return "부분 충족" if "적재" in part and "적재" in text else UNKNOWN
    if (
        policy.DEGREE.search(part)
        and not re.search(r"졸업증명서|학력\s*무관", part)
        and policy.degree_result(part, text.splitlines()) != "충족"
    ):
        flags.append("학위 증빙 확인")
        return UNKNOWN
    partner = re.search(r"([가-힣]+)(?:와|과) 협업", part)
    if partner and partner[1] not in text:
        flags.append("협업 대상 불일치")
        return "유사 경험" if "협업" in text or "함께" in text else UNKNOWN
    domain = re.findall(
        r"[가-힣]{2,}업(?=\s|,|$)|[가-힣]+(?=·[가-힣]+ 등 산업)|광고|마케팅|이커머스|자사몰|쇼핑몰|유통|마케터|물류|화장품",
        part,
    )
    if domain and not any(d in text for d in domain):
        flags.append("대상 업종 또는 직무 확인 필요")
        shared = terms(part) & terms(text) - {"업무", "데이터", "운영", "자동화", "관리", "처리", "분석"}
        return "부분 충족" if shared and level in ("충족", "부분 충족") else UNKNOWN
    missing = [g for g in rule["tool_groups"] if not any(skill_evidence(w, text, part) for w in g)]
    if missing:
        flags.append("필수 기술 근거 미확인" if task.get("group", "required") == "required" else "기술 근거 미확인")
        if len(missing) == len(rule["tool_groups"]):
            return UNKNOWN
        return "부분 충족" if level == "충족" else level
    if level == "유사 경험" and "또는" in part and not (terms(part) & terms(text)):
        flags.append("대안에 해당하는 근거 확인 필요")
        return UNKNOWN
    if re.search("자동 복구|자동복구", part) and not re.search(r"자동\s*복구|자동으로\s*복구", text):
        flags.append("자동 수행 여부 확인")
        return UNKNOWN
    if level == "충족" and re.search(r"중급|고급|능통|숙련", part):
        flags.append("요구 숙련도 확인")
    return level


def duty_bullets(lines):
    """Recover explicit duty bullets within a marked section."""
    active = False
    rows = []
    for n, line in enumerate(lines, 1):
        if re.sub("[^가-힣]", "", line) in ("주요업무", "담당업무"):
            active = True
        elif active and re.fullmatch(r"\[(?!.*(?:자격|우대|조건|요건|복지|기술스택))[^\]]+\](?:\s*업무 자동화)?", line.strip()):
            continue
        elif active and re.match(r"^\s*(?:[-•ㆍ*]|ㄴ\s+|\.\s)\s*\S", line):
            if not re.search(r"소속|배치 예정", line):
                rows.append({"line": n, "parts": [line]})
        elif line.strip():
            active = False
    return rows


def wrapped_qualifications(lines):
    """Return inclusive source spans only for paired, explicit section headings."""
    keys = [re.sub("[^가-힣]", "", line) for line in lines]
    for i, key in enumerate(keys):
        if key != "이런분들을" or keys[i+1:i+2] != ["찾고있어요"]:
            continue
        start = i + 2
        stop = next((j for j in range(start, len(keys))
                     if keys[j].startswith(("합류여정", "마감일", "지원방법", "근무조건", "포지션의",
                                            "이런분들을", "모든우대", "자신의전문", "채용절차"))), len(keys))
        mid = next((j for j in range(start, stop)
                    if keys[j:j+3] == ["이런경험이", "있으시면", "더욱좋아요"]), None)
        if mid is None:
            continue
        for group, a, b in (("required", start, mid), ("preferred", mid+3, stop)):
            bullets = [j for j in range(a, b) if lines[j].lstrip().startswith(("ㆍ", "•"))]
            for j, end in zip(bullets, bullets[1:] + [b]):
                yield group, j+1, end


def restore_explicit_sections(posting, lines):
    """Keep explicit labels and duty sections even when the model extracted only qualifications."""
    duties = {r["line"] for r in duty_bullets(lines)}
    labels = {}
    stack = False
    for n, line in enumerate(lines, 1):
        label = re.match(r"^\s*(필수\s*요건|우대\s*요건|(?:담당|주요)?업\s*무)\s*[:：]\s*\S", line)
        if label:
            labels[n] = ("required" if label[1].startswith("필수") else
                         "preferred" if label[1].startswith("우대") else "duties")
        elif n > 1 and re.sub("[^가-힣]", "", lines[n-2]) in ("주요업무", "담당업무"):
            if re.search(r"(?:수행|작성|설계|개발|운영|구축|관리|분석|제작|지원|기획|검수)(?:[ ,.·/]|$)", line) and not re.search(
                    r"소속|예정|이상|경험자|자격|우대|안녕|^\[", line):
                duties.add(n)
        if re.search(r"사내에서 쓰는 기술|^기술\s*스택\s*$", line):
            stack = True
        elif stack and re.match(r"^\s*[-•ㆍ]", line):
            if any(r["line"] == n for r in posting["duties"]):
                labels[n] = "additional"
        elif line.strip():
            stack = False
    # Flattened table headers can place '우대사항' immediately before the first duty.
    headers = [re.sub(r"\s", "", line) for line in lines]
    for row in posting["duties"]:
        n = row["line"]
        if not 1 <= n <= len(lines):
            continue
        if re.search(r"경력자$|경험보유자$", headers[n-1]) and "경력사항" in headers[max(0, n-10):n-1]:
            labels.setdefault(n, "required")
        prior = headers[max(0, n-15):n-1]
        if "담당업무" in prior:
            start = len(prior) - 1 - prior[::-1].index("담당업무")
            columns = prior[start+1:]
            if ("인원" in columns and "우대사항" in columns[:columns.index("인원")]
                    and not any(h in ("지원자격", "필수요건", "우대사항", "자격요건")
                                for h in columns[columns.index("인원")+1:])):
                duties.add(n)
    for group, first, last in wrapped_qualifications(lines):
        labels[first] = group
        duties.difference_update(range(first+1, last+1))
        for name in (*GROUPS, "duties"):
            posting[name] = [r for r in posting[name] if not first < r["line"] <= last]
    restored = []
    for n in sorted(duties | labels.keys()):
        target = labels.get(n, "duties")
        for group in (*GROUPS, "duties"):
            if group != target:
                posting[group] = [row for row in posting[group] if row["line"] != n]
        if not any(row["line"] == n for row in posting[target]):
            posting[target].append({"line": n, "parts": [lines[n-1]]})
            restored.append(n)
    return restored


def recover_sections(posting, lines):
    posting["duties"] = duty_bullets(lines)
    group = None
    for n, line in enumerate(lines, 1):
        heading = re.sub("[^가-힣]", "", line)
        if heading in ("자격요건", "지원자격", "필수요건", "주요요건"):
            group = "required"
        elif heading in ("우대사항", "우대요건"):
            group = "preferred"
        elif group and re.match(r"^\s*(?:[-•ㆍ*]|\.\s)\s*\S", line):
            if re.search(r"(?:경력|학력)\s*무관", line):
                continue
            target = "preferred" if "우대" in line else group
            posting[target].append({"line": n, "parts": [line]})
        elif line.strip():
            group = None


def unique_conditions(posting, lines):
    rows = {}
    for group in (*GROUPS, "duties"):
        for row in posting[group]:
            n = row["line"]
            lookup(lines, n)
            if not row["parts"]:
                raise ValueError("Empty condition")
            rows.setdefault(n, {}).setdefault(group, []).extend(row["parts"])
    for n, groups in rows.items():
        quote = lookup(lines, n)
        if len(groups) > 1:
            mixed = re.fullmatch(r"(.+?)\s*\(((?:[^()]|\([^()]*\))+우대)\)\s*", quote)
            if mixed and "required" in groups and "preferred" in groups:
                yield n, "required", [mixed[1].strip()], True
                yield n, "preferred", [mixed[2]], True
                continue
            heading = next((re.sub("[^가-힣]", "", h) for h in reversed(lines[:n-1])
                            if re.sub("[^가-힣]", "", h) in
                            ("주요업무", "담당업무", "자격요건", "지원자격", "우대사항", "근무조건")), "")
            section = {"주요업무": "duties", "담당업무": "duties", "자격요건": "required",
                       "지원자격": "required", "우대사항": "preferred"}.get(heading)
            group = "preferred" if "우대" in quote else section if section in groups else "additional"
        else:
            group = next(iter(groups))
        parts = list(dict.fromkeys(groups.get(group, [quote])))
        if group == "required" and "필수" not in quote and re.search(
            r"(?:있으?시면|있으면|분이면)\s*좋(?:아요|습니다)[.!]?\s*$", quote
        ):
            group = "preferred"
        yield n, group, parts, False


def work_context(posting, lines):
    """Keep original line numbers, but interpret continuations in the same bullet."""
    context = {}
    bullet = re.compile(r"^\s*[-•ㆍ·*]\s*\S")
    headings = {"자격요건", "지원자격", "경력사항", "우대사항", "주요업무", "담당업무", "근무조건", "복리후생"}
    seen = {r["line"] for group in (*GROUPS, "duties") for r in posting[group]}
    section = ""
    for n, text in enumerate(lines, 1):
        key = re.sub("[^가-힣]", "", text)
        if key in headings:
            section = key
            continue
        if section == "경력사항" and not bullet.match(text):
            section = ""
        if section == "경력사항" and n not in seen and re.search(
                r"경력자|역량|가능자|인력 간$|고객사|프로젝트|요구사항", text):
            group = "preferred" if "우대" in text else "required"
            posting[group].append({"line": n, "parts": [text]})
            seen.add(n)
        if n not in seen or not bullet.match(text):
            continue
        end = n
        while end < len(lines) and end-n < 3:
            after = lines[end].strip()
            if (not after or bullet.match(after) or re.sub("[^가-힣]", "", after) in headings
                    or re.match(r"^[\[\d※■📋]", after)):
                break
            if not (re.search(r"(?:,| 및| 간|을|를|에|라도|위한|대상)$", lines[end-1].strip())
                    or re.match(r"^(?:통한 |대한 |프로젝트 커뮤니케이션|장비 등)", after)):
                break
            end += 1
        if end > n:
            for i in range(n, end+1):
                context[i] = [n, end]
    for _, first, last in wrapped_qualifications(lines):
        if last > first:
            context[first] = [first, last]
    return context


def split_conditions(posting, lines):
    tasks = {}
    for n, group, parts, mixed in unique_conditions(posting, lines):
        quote = lookup(lines, n)
        if mixed:
            i = 1 if group == "required" else 2
            tasks[f"L{n}_{i}"] = {"group": group, "line": n, "quote": quote, "part": parts[0]}
            continue
        if any(not p.strip() or p not in quote for p in parts) or terms(quote) - terms(
            " ".join(parts)
        ):
            parts = [quote]
        # Restore full sentences fragmented into individual words.
        fragmented = len(parts) >= 5 and all(len(p.split()) == 1 for p in parts)
        if fragmented or policy.linked_actions(quote) or re.search(
            r"또는|혹은|중\s*(?:1|한)|필수\).+필수\)", quote
        ):
            parts = [quote]
        elif group == "additional" and ":" in quote and "," in quote:
            parts = [s.strip() for s in quote.split(":", 1)[1].split(",") if s.strip()]
        elif group == "duties" and len(parts) == 1 and " 또는 " not in quote:
            parts = re.split(r"\s+및\s+", parts[0])
        if len(parts) > 1 and group == "duties" and any(len(terms(p)) < 2 for p in parts):
            parts = [quote]
        for i, part in enumerate(parts, 1):
            tasks[f"L{n}_{i}"] = {"group": group, "line": n, "quote": quote, "part": part}
    if not tasks:
        raise ValueError("No assessable conditions")
    return tasks


def check_sections(posting, lines):
    # Surface skipped bullets in clearly marked sections without inferring a match.
    headings = {
        "자격요건": "required",
        "지원자격": "required",
        "필수요건": "required",
        "필요요건": "required",
        "우대요건": "preferred",
        "우대사항": "preferred",
    }
    covered = {row["line"] for group in (*GROUPS, "duties") for row in posting.get(group, [])}
    group, skipped = None, []
    for n, line in enumerate(lines, 1):
        heading = re.sub(r"[^가-힣]", "", line)
        if heading in headings:
            group = headings[heading]
        elif group and (re.match(r"^\s*(?:[-•*]|\d{1,2}[.)])\s+", line)
                        or re.search(r"분입니다[.]?$", line.strip())):
            if re.search(r"(?:경력|학력)\s*무관", line):
                continue
            if n not in covered:
                if re.search(
                    r"경력\s*\(?연수\s*무관|(?:전공|나이/성별|성별)\s*[:：]?\s*(?:성별\s*)?무관\s*$"
                    r"|처음이어도 괜찮", line
                ):
                    continue
                if group == "required" and re.fullmatch(r".+?\([^()]+우대\)\s*", line):
                    skipped.append({"line": n, "group": "required", "quote": line, "final": UNKNOWN})
                target = "preferred" if "우대" in line else group
                if re.search(r"고용형태\s*[:：]|근무평가를 실시|본채용 여부|근무장소는 상이", line):
                    target = "notice"
                skipped.append({"line": n, "group": target, "quote": line, "final": UNKNOWN})
        elif line.strip() and not re.match(r"^\s*<.+>$", line):
            group = None
    return skipped


def submission_review(lines, predicted):
    for n in predicted:
        lookup(lines, n)
    explicit, candidates = [], []
    required_list = False
    for n, line in enumerate(lines, 1):
        compact = re.sub(r"\s", "", line)
        if re.fullmatch(r"[\[*■<]*(필수첨부|필수제출(?:서류)?|제출필수)[\]*:>]*", compact):
            candidates.append(n)
            required_list = True
            continue
        if required_list and re.match(r"^\s*[-•*]\s+", line):
            candidates.append(n)
            if not re.search("선택|면제|제외|해당자|경우|아님|불필요|않|예시", compact):
                explicit.append(n)
            continue
        if compact:
            required_list = False
        if re.search("제출|포트폴리오|사전인터뷰|첨부", compact):
            candidates.append(n)
            if re.search("필수제출|제출필수|반드시제출|필수첨부|포트폴리오.{0,24}(?:발표|제출)(?:는|은)?(?:모두)?필수", compact) and not re.search(
                "아님|아니|없|선택|면제|불필요|제외|경우|해당자|않", compact
            ):
                explicit.append(n)
    return {
        "explicit": explicit,
        "missed_by_model": sorted(set(explicit) - set(predicted)),
        "needs_review": sorted(set(predicted) - set(explicit)),
        "context": {n: lookup(lines, n) for n in sorted(set(candidates + predicted))},
    }


def grounded_refs(task, refs, entries):
    """Prefer a source showing a tool in action over unrelated or skill-only hits."""
    refs = list(dict.fromkeys(refs))
    for ref in refs:
        lookup(entries, ref)
    part = normalize(task["part"])
    tools = set(TECH.findall(part))
    if not tools:
        return refs

    def strength(entry):
        text = normalize(entry["text"])
        hit = any(contains_term(t, text) for t in tools)
        applied = any(s["section"] in ("experience", "projects", "operations") for s in entry["sources"])
        return int(hit) + int(hit and applied)

    best = max(range(1, len(entries) + 1), key=lambda n: strength(entries[n - 1]))
    if (
        refs
        and strength(entries[best - 1]) == 2
        and not any(strength(entries[n - 1]) == 2 for n in refs)
    ):
        return [best, *refs[:2]]
    return refs
