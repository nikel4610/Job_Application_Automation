"""Split only recognizable recruitment layouts. All offsets refer to the original lines."""
import re


def heading(line):
    return re.sub("[^가-힣]", "", line)


def duty_roles(lines, headings):
    """Separate named roles with nested duty lists and a shared qualification section."""
    starts = [i for i, h in enumerate(headings) if h in ("담당업무", "주요업무")]
    if len(starts) != 1:
        return []
    start = starts[0]
    end = next((i for i in range(start+1, len(lines))
                if headings[i] in ("자격요건", "지원자격", "공통자격요건")), None)
    if end is None:
        return []
    rows = []
    for i in range(start+1, end):
        if not rows and re.fullmatch(r"(?:모집분야\s*)?분야별\s*\d+명\s*모집", lines[i]):
            continue
        match = re.fullmatch(r"(?:[•ㆍ·]|\d+[.)])\s*([^-•ㆍ·:]{1,45}(?:엔지니어|개발자|분석가|디자이너|담당자))", lines[i])
        if match:
            rows.append((i, match[1]))
        elif not rows or not re.match(r"^[-•ㆍ]\s*\S", lines[i]):
            return []
    if len(rows) < 2 or len({name for _, name in rows}) != len(rows):
        return []
    parts = []
    for idx, (i, name) in enumerate(rows):
        stop = rows[idx+1][0] if idx+1 < len(rows) else end
        if stop <= i+1:
            return []
        text = [lines[0], name, *lines[2:start+1], *lines[i+1:stop], *lines[end:]]
        parts.append(dict(role=name, start=i+1, end=stop, text="\n".join(text),
                          nested_duties=True, linked_duties_only=False, detail_start=start+1,
                          detail_end=len(text) - len(lines) + end))
    return parts


def bracket_roles(lines, headings):
    """A position heading must introduce its own duties and qualification block."""
    rows = []
    for i, line in enumerate(lines[:-1]):
        match = re.fullmatch(r"【\s*([^【】]+?)\s*】(?:\s*※.*)?", line)
        if match and headings[i+1] in ("주요업무", "담당업무"):
            rows.append((i, match[1]))
    if len(rows) < 2 or len({name for _, name in rows}) != len(rows):
        return []
    end = next((i for i in range(rows[-1][0]+2, len(lines))
                if headings[i] in ("공통사항", "공통자격요건", "근무조건", "전형절차")), len(lines))
    prefix = 2
    while prefix+1 < rows[0][0] and lines[prefix] in ("경력", "학력", "근무형태", "근무지역"):
        prefix += 2
    parts = []
    for idx, (i, name) in enumerate(rows):
        stop = rows[idx+1][0] if idx+1 < len(rows) else end
        detail = lines[i+1:stop]
        if not any(re.search(r"자격\s*요건|지원\s*자격|학력\s*및\s*경력", t) for t in detail):
            return []
        text = [lines[0], name, *lines[2:prefix], *detail, *lines[end:]]
        parts.append(dict(role=name, start=i+1, end=stop, text="\n".join(text),
                          linked_duties_only=False, detail_start=prefix+1, detail_end=prefix+len(detail)))
    return parts


def needs_split(lines):
    headings = [heading(line) for line in lines]
    sections = "".join("D" if h in ("담당업무", "주요업무") else "Q"
                       if h in ("자격요건", "지원자격") else "" for h in headings)
    title = lines[1] if len(lines) > 1 else ""
    site_table = ["사업장", "모집부문", "경력구분", "담당업무", "자격및우대사항", "근무지"]
    return bool(any(headings[i:i+6] == site_table for i in range(len(headings)-5))
                or re.search(r"각\s*부문|부문별|직무별|(?<![가-힣])전\s*부문", title)
                or sections.count("DQ") > 1 or headings.count("상세확인및지원하기") > 1
                or duty_roles(lines, headings) or bracket_roles(lines, headings))


def stack_columns(lines, paths):
    """Map single-role HTML cells back to complete, unique lines of this revision."""
    from bs4 import BeautifulSoup

    groups = {"담당업무": "duties", "주요업무": "duties", "테크스택": "additional",
              "기술스택": "additional", "우대사항": "preferred", "자격요건": "required",
              "지원자격": "required", "필수요건": "required"}
    compact = [re.sub(r"\s+", "", line) for line in lines]
    department = ["근무부서", "담당업무", "자격요건", "우대사항"]
    if not {"테크스택", "기술스택", "근무부서"}.intersection(compact):
        return {}
    text = "".join(compact)
    offsets = {0: 0}
    size = 0
    for i, line in enumerate(compact, 1):
        size += len(line)
        offsets[size] = i
    for path in paths:
        soup = BeautifulSoup(path.read_text(encoding="utf-8-sig"), "html.parser")
        for table in soup.select(".user_content table"):
            rows = [[re.sub(r"\s+", "", cell.get_text()) for cell in tr.find_all(["td", "th"], recursive=False)]
                    for tr in table.find_all("tr") if tr.find_parent("table") is table]
            rows = [row for row in rows if any(row)]
            if len(rows) != 2:
                continue
            headers, cells = rows
            if (len(headers) != len(cells)
                    or (headers != department and not {"테크스택", "기술스택"}.intersection(headers))
                    or not {"담당업무", "주요업무"}.intersection(headers)):
                continue
            block = "".join(headers + cells)
            if text.count(block) != 1:
                continue
            pos = text.index(block) + len("".join(headers))
            mapping = {}
            for header, cell in zip(headers, cells):
                end = pos + len(cell)
                if pos not in offsets or end not in offsets:
                    break
                if headers == department and header == "근무부서":
                    mapping.update(dict.fromkeys(range(offsets[pos]+1, offsets[end]+1), "department"))
                elif header in groups:
                    for n in range(offsets[pos]+1, offsets[end]+1):
                        mapping[n] = ("required" if groups[header] == "additional"
                                      and re.search(r"필수(?!\s*(?:아님|제외))", lines[n-1])
                                      else groups[header])
                pos = end
            else:
                return mapping
    return {}


def table_rows(lines, paths):
    """Trust saved HTML boundaries only if every row matches this exact text revision."""
    from bs4 import BeautifulSoup

    offsets = {0: 0}
    text = ""
    for i, line in enumerate(lines, 1):
        text += re.sub(r"\s+", "", line)
        offsets[len(text)] = i
    for path in paths:
        soup = BeautifulSoup(path.read_text(encoding="utf-8-sig"), "html.parser")
        rows = []
        for table in soup.select(".user_content table"):
            active = False
            for tr in table.find_all("tr"):
                if tr.find_parent("table") is not table:
                    continue
                cells = [re.sub(r"\s+", "", c.get_text()) for c in tr.find_all(["td", "th"], recursive=False)]
                if len(cells) >= 3 and cells[0] in ("모집분야", "모집부문") and cells[1] == "담당업무":
                    active = True
                    continue
                if not active or not any(cells):
                    continue
                if len(cells) < 3 or not all(cells[:3]):
                    rows = []
                    break
                row = "".join(cells)
                if text.count(row) != 1:
                    rows = []
                    break
                pos = text.index(row)
                bounds = [pos]
                for cell in cells[:3]:
                    bounds.append(bounds[-1]+len(cell))
                if not all(n in offsets for n in bounds):
                    rows = []
                    break
                rows.append(tuple(offsets[n] for n in bounds))
            else:
                continue
            break
        if len(rows) >= 2 and all(a[3] <= b[0] for a, b in zip(rows, rows[1:])):
            return rows
    return []


def role_rows(lines, headings, end):
    links = [i for i in range(3, end) if headings[i] == "상세확인및지원하기"]
    if len(links) >= 2:
        rows = []
        for i, nxt in zip(links, links[1:] + [end+1]):
            stop = nxt - 1
            if lines[stop-1] in ("신입", "경력", "신입/경력", "경력무관"):
                stop -= 1
            rows.append((i-1, i, stop))
        return rows
    duties = [i for i in range(3, end) if headings[i] in ("담당업무", "주요업무")]
    starts = []
    for i, stop in zip(duties, duties[1:] + [end]):
        if not any(h in ("자격요건", "지원자격") for h in headings[i+1:stop]):
            return []
        start = i-1
        for j in range(i-2, max(1, i-5), -1):
            if lines[j] in ("경력", "신입", "신입/경력"):
                start = j
                break
            if headings[j] in ("자격요건", "지원자격", "우대사항") or lines[j].startswith(("-", "ㆍ", "•", "·")):
                break
        starts.append(start)
    return list(zip(starts, duties, starts[1:] + [end]))


def split_roles(lines, paths=()):
    headings = [heading(line) for line in lines]
    nested = duty_roles(lines, headings) or bracket_roles(lines, headings)
    if nested:
        return nested
    end = next((i for i in range(2, len(lines)) if headings[i] in (
        "근무조건", "근무환경", "전형절차", "채용절차", "공통사항", "접수기간및방법"
    ) or lines[i].startswith("마감일 ")), len(lines))
    table = any(headings[i] in ("모집분야", "모집부문") and headings[i+1] == "담당업무"
                and "우대" in headings[i+2] for i in range(2, end-2))
    if table:
        rows = table_rows(lines, paths)
    else:
        rows = [(a, b, None, c) for a, b, c in role_rows(lines, headings, end)]
    if len(rows) < 2 or any(stop > end for _, _, _, stop in rows):
        return []
    first = rows[0][0]
    shared = []
    for i in range(2, first-1, 2):
        if lines[i] not in ("경력", "학력", "근무형태", "근무지역", "고용형태"):
            break
        shared.extend(lines[i:i+2])
    common = next((i for i in range(2 + len(shared), first)
                   if headings[i].startswith("공통") or re.match(r"^(?:근무형태|근무지역|고용형태)\s*[:：]", lines[i])), first)
    shared.extend(lines[common:first])
    parts = []
    for start, body, qualification, stop in rows:
        name = " ".join(lines[start:body]).strip("📋 ")
        if not name or len(name) > 100 or name.startswith(("-", "ㆍ", "•", "·")) or stop <= body:
            return []
        if name in ("담당업무", "주요업무", "모집분야", "모집부문", "직무 소개"):
            return []
        detail = lines[body:stop]
        if qualification is not None:
            requirements = lines[qualification:stop]
            if headings[qualification] not in ("자격요건", "지원자격"):
                requirements = ["자격 및 우대사항", *requirements]
            detail = ["담당업무", *lines[body:qualification], *requirements]
        part = [lines[0], name, *shared, *detail, *lines[end:]]
        linked_duties_only = headings[body] == "상세확인및지원하기" and not any(
            re.search(r"지원자격|자격요건|필수요건|지원요건|지원조건|필수조건", h)
            for h in headings[body:stop]
        )
        parts.append(dict(role=name, start=start+1, end=stop, text="\n".join(part),
                          linked_duties_only=linked_duties_only,
                          detail_start=3+len(shared), detail_end=2+len(shared)+len(detail)))
    if len({p["role"] for p in parts}) != len(parts):
        return []
    return parts


def restore_role_sections(posting, lines, part):
    """Recover missing explicit bullets only inside this role, never in the shared footer."""
    groups = {"담당업무": "duties", "주요업무": "duties", "자격요건": "required",
              "지원자격": "required", "우대사항": "preferred", "우대조건": "preferred",
              "자격및우대사항": "additional"}
    if part["linked_duties_only"]:
        # Application steps are not qualifications. Keep explicit shared conditions.
        for group in set(groups.values()):
            posting[group] = [
                row for row in posting[group]
                if row["line"] < part["detail_start"]
                or (group == "duties" and row["line"] <= part["detail_end"])
                or (part["detail_end"] < row["line"] <= len(lines) and group != "duties"
                    and re.search("필수|우대|공통 자격", lines[row["line"]-1]))
            ]
    seen = {row["line"] for group in set(groups.values()) for row in posting[group]}
    duty_lines = set()
    section = None
    restored = []
    for n in range(part["detail_start"], part["detail_end"]+1):
        line = lines[n-1]
        label = heading(line)
        field = re.match(r"^\d+[.)]\s*(학력\s*및\s*경력|우대사항|자격요건)\s*[:：]\s*\S", line)
        if field:
            section = "preferred" if field[1] == "우대사항" else "required"
            for group in set(groups.values()):
                posting[group] = [r for r in posting[group] if r["line"] != n]
            posting[section].append({"line": n, "parts": [line]})
            restored.append(n)
            continue
        if label in groups:
            section = groups[label]
            continue
        if not section:
            continue
        bullet = re.match(r"^(?:[-ㆍ•·]|\*)\s*\S", line)
        if not bullet and (section not in ("required", "preferred") or "상세 확인 및 지원하기" not in part["text"]):
            continue
        if re.search(r"(성별|경력|학력)\s*[:：]?\s*무관|^ㆍ신입 및 경력$", line):
            continue
        group = "preferred" if "우대" in line else section
        if n in seen:
            if section == "duties" and group == section:
                duty_lines.add(n)
            continue
        posting[group].append({"line": n, "parts": [line]})
        restored.append(n)
    # A bullet under a dedicated duty heading must not become a hiring requirement.
    for group in ("required", "preferred", "additional"):
        for row in posting[group]:
            if row["line"] in duty_lines:
                posting["duties"].append(row)
        posting[group] = [row for row in posting[group] if row["line"] not in duty_lines]
    return restored


def recommendation_block(part):
    """A local assignment overrides a broad Seoul listing."""
    location = re.search(r"(?m)^[•·ㆍ -]*근무(?:지(?:역)?|장소)\s*[:：]\s*([^\n]+)", part["text"])
    outside = r"평택|호남권|경기|인천|제주|부산|대전|대구|광주|울산|세종|강원|충[남북]|전[남북]|경[남북]|판교|포항"
    if re.search(rf"(?:^|[\s(【\[])(?:{outside})(?:시|도)?(?:\s|[)】\]]|$)", part["role"]) or (
        location and "서울" not in location[1] and re.search(outside, location[1])
    ):
        return "서울 외 근무지"
    if re.search(r"(?m)^[•·ㆍ -]*(?:고용|근무)형태\s*[:：]\s*(?:계약직|인턴|파견직)(?!.*[,/·]\s*정규직)", part["text"]):
        return "정규직 직접 지원 미확인"
    return None
