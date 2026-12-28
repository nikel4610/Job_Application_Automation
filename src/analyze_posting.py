"""Compare one local job posting with two reviewed profiles via local Ollama."""

import argparse
import hashlib
from http.client import HTTPException as HTTPError
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

if not __package__:  # Keep direct script execution compatible with module imports.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import job_store
from src.collection.sources import conversion_notice
from src.analysis import evidence_checks
from src.analysis import review_policy as policy
from src.analysis.roles import needs_split, split_roles, recommendation_block, restore_role_sections, stack_columns
from src.analysis.conditions import (
    GROUPS,
    UNKNOWN,
    assess,
    check_sections,
    contains_term,
    skill_evidence,
    grounded_refs,
    lookup,
    recover_sections,
    restore_explicit_sections,
    work_context,
    requirement,
    split_conditions,
    submission_review,
    terms,
)
from src.analysis.ollama import EXTRACT, LEVEL, MODEL, PROMPTS, TEXT, generate, record

DATA = job_store.DATA
ROLES = ("automation", "data_engineer")


def catalog(profiles):
    # One candidate. Preserve every occurrence of shared evidence in both PDFs.
    items = {}
    versions = {}
    for role in ROLES:
        versions[role] = {}
        for section, rows in profiles[role].items():
            for row in rows:
                text = row["text"]
                items.setdefault(text, []).append(
                    {"version": role, "section": section, "pages": row["pages"]}
                )
                if section in ("summary", "motivation"):
                    versions[role].setdefault(section, []).append(text)
        if not any(profiles[role].values()):
            raise ValueError("Missing profile")
    return [{"text": k, "sources": v} for k, v in items.items()], versions


def resume_signals(title, duties):
    patterns = {
        "data_engineer": (
            r"(?:DB|데이터베이스)\s*엔지니어|데이터\s*(?:엔지니어|플랫폼)|\bdata\s*(?:engineer(?:ing)?|system)\b",
            r"(?:데이터|data).{0,25}(?:수집|정제|전처리|적재|표준화|품질|파이프라인|pipeline|ingestion)"
            r"|(?:DB|데이터베이스).{0,60}(?:패치|마이그레이션|튜닝)|데이터\s*플랫폼.{0,15}(?:설계|구축)|(?:수집|정제|표준화).{0,25}적재|마트를?\s*설계|\b(?:ETL|ELT)\b"
            r"|데이터\s*(?:추출|큐레이션|처리\s*파이프라인)|(?:대용량|대규모).{0,12}데이터\s*(?:생성|처리)"
            r"|(?:실시간|Kafka|Redis Stream).{0,24}스트림.{0,12}(?:처리|관리|분석)"
            r"|데이터\s*캐스팅.{0,16}(?:설계|구현|개발)",
        ),
        "automation": (
            r"AI\s*엔지니어|\bAI\s+Engineer\b|기술\s*지원|시스템\s*운영|인프라|솔루션\s*지원|업무\s*자동화|agent\s*evaluations?|에이전트\s*평가",
            r"(?:장애|오류).{0,20}(?:대응|분석|처리|진단|복구)|트러블슈팅|기술\s*지원|업무\s*자동화"
            r"|(?:인프라|시스템|서버|솔루션).{0,16}(?:운영|유지보수|설치|이중화)"
            r"|(?:agent|에이전트|LLM|AI\s*모델).{0,24}(?:평가|검수)"
            r"|테스트\s*자동화|코딩\s*에이전트.{0,30}(?:개발|활용)|\bSM\s*운영"
            r"|(?:서버|시스템).{0,16}(?:관리\s*프로그램|관리.{0,8}모니터링)|관리\s*프로그램\s*개선"
            r"|(?:IT\s*인프라|서버|server).{0,42}(?:기술\s*제안|솔루션\s*제안|인프라\s*제안)",
        ),
    }
    hits = {role: [n for n, quote in duties.items() if re.search(work, quote, re.I)]
            for role, (_, work) in patterns.items()}
    named = [role for role, (name, _) in patterns.items() if re.search(name, title, re.I)]
    return named, hits


def select_resume(title, tasks, versions, model_choice):
    """Choose emphasis, never infer applicant skills from the job description."""
    if not all(versions.get(role, {}).get("summary") for role in ROLES):
        return model_choice, []
    # Count each duty line once per document, even if split into many tasks.
    duties = {t["line"]: t.get("context", t["quote"]) for t in tasks.values() if t["group"] == "duties"}
    named, hits = resume_signals(title, duties)
    # Only use a domain tie-break when one version actually describes the related work.
    for domain, focus in (
        (r"의료(?:용|기기|진|영상)[^.]{0,25}(?:개발|설계|화면|검증)|영상\s*(?:처리|분석)\s*(?:시스템|파이프라인)",
         r"(?:MRI|CT 영상).{0,60}(?:실험|전처리|분할)"),
        (r"테스트\s*자동화|테스트.{0,12}결함\s*관리", r"반복.{0,12}자동화"),
    ):
        rows = [n for n, line in duties.items() if re.search(domain, line)]
        specific = [role for role in ROLES if any(re.search(focus, text)
                    for text in versions[role].get("motivation", []))]
        if rows and len(specific) == 1:
            return specific[0], rows[:2]
    # Prefer concrete document processing over a generic AI title and evaluation signal.
    if (named == ["automation"] and re.search(r"AI\s*(?:엔지니어|Engineer)", title, re.I)
            and hits["automation"] and all(re.search(r"에이전트|LLM", duties[n], re.I)
                                           for n in hits["automation"])):
        processing = [n for n in hits["data_engineer"]
                      if re.search(r"문서\s*데이터.{0,20}(?:정제|전처리)", duties[n])]
        if processing:
            return "data_engineer", processing[:2]
    if len(named) == 1 and hits[named[0]]:
        choice = named[0]
    elif not named and bool(hits["automation"]) != bool(hits["data_engineer"]):
        choice = "automation" if hits["automation"] else "data_engineer"
    else:
        return model_choice, []
    return choice, sorted(hits[choice])[:2]


def version_reason(recommendation, versions):
    if recommendation == UNKNOWN:
        return UNKNOWN
    labels = {"automation": "AI 업무 자동화 및 시스템 운영", "data_engineer": "데이터 엔지니어"}
    parts = [f"추천 문서: {labels[recommendation]}"]
    for role in (recommendation, next(r for r in ROLES if r != recommendation)):
        version = versions[role]
        focus = version.get("summary") or version.get("motivation")
        if focus:
            parts.append(f"{labels[role]} 소개: {focus[0].split('. ')[0]}")
    parts.append("추천 이유는 두 문서의 강조점과 조건별 근거를 대조해 확인하세요.")
    return "\n".join(parts)


def load_profile(kind):
    def read(name):
        return json.loads((DATA / name).read_text(encoding="utf-8-sig"))

    if kind == "extended":
        bundle = read("profile-v2/profile.json")
        profiles, mapping = bundle["profiles"], bundle["experience_map"]
        sources = bundle["pdf"]
    elif kind == "basic":
        profiles = read("profiles/resumes.json")
        mapping = (
            read("profiles/experience_map.json")
            if (DATA / "profiles/experience_map.json").exists()
            else None
        )
        sources = read("selection.json")
    else:
        raise ValueError(f"Unknown profile: {kind}")

    versions = {}
    for role in ROLES:
        digest = hashlib.sha256((DATA / "resumes" / f"{role}.pdf").read_bytes()).hexdigest()
        if digest != sources[role]["sha256"]:
            raise ValueError(f"{role}.pdf와 {kind} 프로필의 버전이 다릅니다. 프로필을 갱신하세요.")
        versions[role] = digest
    return profiles, mapping, {"kind": kind, "resume_sha256": versions}


def match_evidence(call, tasks, entries):
    for task in tasks.values():
        task.update(requirement(task["part"]))
        words = terms(task["part"])
        overlaps = {
            i: sorted(w for w in words if contains_term(w, e["text"])) for i, e in enumerate(entries, 1)
        }
        # Prefer distinctive terms to frequent words shared by many entries.
        frequency = {w: sum(w in found for found in overlaps.values()) for w in words}
        ranked = sorted(
            (n for n in overlaps if overlaps[n]),
            key=lambda n: -sum(1 / frequency[w] for w in overlaps[n]),
        )
        task["candidates"] = {n: overlaps[n] for n in ranked[:4]}
    match_schema = record(
        ids={
            "type": "array",
            "maxItems": 3,
            "items": {"type": "integer", "minimum": 1, "maximum": len(entries)},
        },
        level=LEVEL,
    )
    matches = call(
        "match",
        {"conditions": tasks, "evidence": {n: e["text"] for n, e in enumerate(entries, 1)}},
        record(**{key: match_schema for key in tasks}),
    )
    if matches.keys() != tasks.keys():
        raise ValueError("Incomplete mapping")
    selected = {}
    for key, task in tasks.items():
        refs = matches[key]["ids"]
        if not isinstance(refs, list) or len(refs) > 3 or matches[key]["level"] not in LEVEL["enum"]:
            raise ValueError("Invalid mapping")
        task["model_ids"] = refs
        task["ids"] = grounded_refs(task, refs, entries)
        for ref in task["ids"]:
            selected[ref] = lookup(entries, ref)
        task["level"] = matches[key]["level"]
    return selected


def review_matches(call, posting, tasks, selected, entry_allowed, documents):
    review_schema = record(
        levels=record(**{key: LEVEL for key in tasks}),
        decision={"enum": ["지원", "보류", "비추천"]},
        reason={**TEXT, "maxLength": 160},
    )
    compact = {
        k: {name: t[name] for name in ("group", "part", "logic", "ids", "level")} for k, t in tasks.items()
    }
    review = call(
        "review",
        {
            "role": posting["role"],
            "conditions": compact,
            "wrapped_lines": {k: t["context"] for k, t in tasks.items() if "context" in t},
            "evidence": {n: e["text"] for n, e in selected.items()},
            "entry_allowed": entry_allowed,
            "submission": documents["context"],
        },
        review_schema,
    )
    return review


def validate_review(review, tasks, selected, entries):
    if (
        review["levels"].keys() != tasks.keys()
        or review.get("recommendation", UNKNOWN) not in (*ROLES, UNKNOWN)
        or not review["reason"].strip()
        or review["decision"] not in ("지원", "보류", "비추천")
    ):
        raise ValueError("Incomplete review")
    profile_texts = [entry["text"] for entry in entries]
    for key, task in tasks.items():
        level = review["levels"][key]
        if level not in LEVEL["enum"]:
            raise ValueError("Invalid review level")
        texts = [selected[ref]["text"] for ref in task["ids"]]
        text = "\n".join(texts)
        task["missing_terms"] = sorted(w for w in terms(task["part"]) if not contains_term(w, text))
        task["final"] = assess(task, text, level)
        if task["group"] == "required":
            missing_domain = evidence_checks.missing_domain(
                task["part"], profile_texts
            )
            if missing_domain:
                task["missing_required_domain"] = missing_domain
                task["flags"].append(f"이력서에서 {missing_domain} 근거 미확인")
        if (task["group"] == "required" and task["final"] != "충족"
                and not {"EXAMPLE", "OR"}.intersection(task["logic"])
                and not re.search(r"중\s*하나|(?:언어|기술)\s*[:：]|\s등", task["part"])):
            missing = [group for group in task["tool_groups"] if not any(
                skill_evidence(word, value, task["part"]) for word in group for value in profile_texts
            )]
            if missing:
                task["missing_required_skill"] = missing
                task["flags"].append("이력서에서 필수 기술 근거 미확인")
        if task["final"] == "충족" and re.search("구축|개발|실무|운영|구현", task["part"]):
            sections = {src["section"] for ref in task["ids"] for src in selected[ref]["sources"]}
            if sections <= {"skills", "training", "qualifications"}:
                task["flags"].append("기술·교육 이외의 수행 근거 필요")
                task["final"] = UNKNOWN
        if (
            task["final"] == "충족"
            and task["ids"]
            and all(
                src["section"] in ("total_experience", "periods")
                for ref in task["ids"]
                for src in selected[ref]["sources"]
            )
            and not task["months"]
        ):
            task["flags"].append("기간 정보만으로 수행 업무 확인 불가")
            task["final"] = UNKNOWN
        if task["ids"] != task["model_ids"]:
            task["flags"].append("기술 일치 후보 보완")
        if task["level"] != level:
            task["flags"].append("모델 판정 변경")
        if len(texts) > 1:
            task["flags"].append("복수 출처의 수행 범위 대조")
        if task["final"] == "충족" and not any(contains_term(w, text) for w in terms(task["part"])):
            task["flags"].append("의미상 일치 여부 대조")
        task["review_level"] = level
        policy.check_context(task, entries)


def source_paths(job):
    number = str(job.get("id", ""))
    if job.get("platform") == "saramin" and number.isdigit():
        return sorted((DATA / "discovery/sources").glob("*/" + number + ".html"), reverse=True)
    return ()


def role_parts(job):
    lines = job["text"].splitlines()
    return split_roles(lines, source_paths(job)) if needs_split(lines) else []


def source_issue(lines, parts=None):
    """Keep ambiguous postings out of both fresh and cached comparisons."""
    if needs_split(lines) and not (split_roles(lines) if parts is None else parts):
        return "review_roles"
    # A category listing can mention recruitment keywords without any job description.
    if any(re.match(r"직종\s*선택\s*:", line) for line in lines) and not any(
        re.search(r"업무|자격|요건|우대|담당|경험|수행", line)
        for line in lines[2:] if not re.match(r"(?:직종\s*)?선택\s*:", line)
    ):
        return "manual_body_required"
    return None


def comparison_profiles(profiles):
    # Keep common experience once and preserve the section and version of every difference.
    common, focus = {}, {role: {} for role in ROLES}
    for section in sorted(set().union(*(profiles[r].keys() for r in ROLES))):
        values = {role: [t["text"] for t in profiles[role].get(section, [])] for role in ROLES}
        shared = [text for text in values[ROLES[0]] if text in values[ROLES[1]]]
        if shared:
            common[section] = shared
        for role, texts in values.items():
            unique = [text for text in texts if text not in shared]
            if unique:
                focus[role][section] = unique
    return {"common": common, "differences": focus}


def related_work(line, versions):
    """Compare concepts in the same sentence, independently of token order and distance."""
    def has(*patterns):
        return any(all(re.search(p, clause, re.I) for p in patterns)
                   for clause in re.split(r"[.!?。;]", line))
    if has(r"AI\s*에이전트|AI Agent", "개발", "검증", "환경"):
        return "automation"
    if (has("로그", "이슈|오류|장애", "추적|해결")
            or has("AI 도구", "개발|테스트|반복 업무", "효율화|자동화")
            or has("소프트웨어|테스트 케이스", "테스트|명세화|리뷰")):
        return "automation"
    if (has("집계", "대시보드|결과보고서|보고서 작성")
            or has(r"SQL", r"튜닝|Tuning")
            or has("데이터", "산출|비교 분석", "생성|로직")):
        return "data_engineer"
    if has(r"의료기기|의료 영상|의료영상", r"영상 처리|영상 분석", r"연구|검증|개발"):
        detailed = [r for r in ROLES if any(re.search(r"MRI|CT 영상", text)
                    and re.search("실험|전처리", text) for text in versions.get(r, {}).get("motivation", []))]
        if len(detailed) == 1:
            return detailed[0]
    if (has("서버|시스템|서비스", "최적화|모니터링|안정화")
            or has("업무|반복", r"\bAI|자동화|줄이", "해결|분석|개선|설계|자동화")
            or has("앱|클라우드|AIoT", "동작 검증|검증 시험|품질검증")):
        return "automation"
    if has("데이터|DB", "정합성|데이터 연동|데이터 품질|정제|전처리|적재"):
        return "data_engineer"


def grounded_comparison(title, duties, review, answer, versions=None):
    """Model relevance alone is insufficient. Require an action tied to the version's focus."""
    named, hits = resume_signals(title, duties)
    related = {
        "automation": r"자동화|장애|트러블슈팅|원인 분석|(?:서버|서비스|시스템).{0,16}(?:안정|모니터링|최적화)"
                      r"|(?:도구|클라우드|에이전트|AI 기능|애플리케이션).{0,24}운영"
                      r"|(?:업무|반복).{0,16}(?:AI|줄이)|(?:에이전트|AI Agent).{0,20}(?:설계|구현)"
                      r"|(?:ITSM|티켓).{0,16}처리|SW 설치.{0,8}지원",
        "data_engineer": r"(?:데이터|DB).{0,20}(?:정확성|정합성|모델링|연동|검수|중복|누락|검증|변환|정규화)"
                         r"|(?:API|외부).{0,18}데이터 연계|SQL.{0,10}(?:개선|튜닝)",
    }
    candidates = {}
    concepts = {n: related_work(line, versions or {}) for n, line in duties.items()}
    for role in ROLES:
        valid = (hits[role] or [n for n in duties if concepts[n] == role]
                 or [n for n, line in duties.items() if re.search(related[role], line, re.I)])
        if not valid:
            continue
        suggested = [answer[role]["line"], review.get("resume_lines", {}).get(role)]
        n = next((n for n in suggested if type(n) is int and n in valid), valid[0])
        candidates[role] = {"line": n, "quote": duties[n]}
    if len(candidates) == 1:
        return next(iter(candidates)), candidates
    if len(named) == 1 and named[0] in candidates:
        return named[0], candidates
    if candidates:
        direct = [r for r in ROLES if answer[r]["fit"] == "직접" and
                  answer[r]["line"] == candidates[r]["line"]]
        if len(direct) == 1:
            return direct[0], candidates
        if answer["choice"] in candidates and any(answer[r]["fit"] != "없음" for r in ROLES):
            return answer["choice"], candidates
    return UNKNOWN, candidates


def apply_resume(result, lines, tasks, review, versions, comparison_review=None):
    """Use only verbatim duty lines for the final resume choice."""
    duties = {t["line"]: t["quote"] for t in tasks.values()
              if t["group"] == "duties" and 0 < t["line"] <= len(lines)
              and lines[t["line"]-1] == t["quote"]}
    choice, matched = select_resume(result["role"], tasks, versions, review.get("recommendation", UNKNOWN))
    matched = [n for n in matched if n in duties]
    comparison = {}
    for role in ROLES:
        n = review.get("resume_lines", {}).get(role)
        if comparison_review:
            pair = comparison_review[role]
            n = pair["line"] if pair["fit"] != "없음" else 0
        if type(n) is int and n in duties:
            comparison[role] = {"line": n, "quote": duties[n]}
    result["resume_comparison"] = comparison
    if comparison_review and not matched:
        contextual = {t["line"]: t.get("context", t["quote"]) for t in tasks.values()
                      if t["line"] in duties}
        choice, comparison = grounded_comparison(result["role"], contextual, review, comparison_review, versions)
        for item in comparison.values():
            item["quote"] = duties[item["line"]]
        result["resume_comparison"] = comparison
    if not matched and choice in comparison:
        matched = [comparison[choice]["line"]]
    result.pop("resume_basis", None)
    result.pop("resume_basis_note", None)
    if not matched:
        choice = UNKNOWN
        result["resume_basis_note"] = ("저장 본문에서 담당업무를 확인하지 못했습니다." if not duties else
                                       "두 이력서 중 하나를 선택할 업무 근거가 부족합니다.")
    if not duties and all(t["line"] in result.get("documents", [])
                          or re.search(r"포트폴리오.*제출|^(?:정규직|계약직)$", t["quote"])
                          for t in tasks.values()) and result["decision"] in ("지원", "검토 후 지원"):
        result["decision"] = "보류"
        result["hold_reason"] = "제출 안내와 고용형태만으로 지원 적합성 판단 불가"
    result["recommendation"] = choice
    result["reason"] = version_reason(choice, versions)
    if matched:
        if len(matched) == 1:
            n = matched[0]
            if (n+1 in duties and re.search(r"(?:,|을|를| 및)$", duties[n].strip())
                    and not re.match(r"^\s*(?:[-•ㆍ*]|\d+[.)])", duties[n+1])):
                matched.append(n+1)
        result["resume_basis"] = [{"line": n, "quote": duties[n]} for n in matched]
        result["reason"] += "\n관련 업무 · " + " / ".join(duties[n] for n in matched)


def compare_duties(call, result, lines, tasks, review, versions, profiles=None):
    if not all(versions[r].get("summary") for r in ROLES):
        return
    # A shared quote alone cannot distinguish two versions. Preserve explicit rule matches.
    if result.get("resume_basis") and select_resume(
            result["role"], tasks, versions, review.get("recommendation", UNKNOWN))[1]:
        return
    duties = {t["line"]: t["quote"] for t in tasks.values() if t["group"] == "duties"}
    if not duties:
        return
    supporting = {}
    for task in tasks.values():
        text = task.get("context", task["quote"])
        if task["group"] in GROUPS and re.search(
                r"수행|구축|커뮤니케이션|일정 관리|요구사항|산출물|업무|프로젝트|실험 설계", text):
            supporting[task["line"]] = {"text": text, "group": task["group"]}
    pair = record(line={"enum": sorted(duties)}, fit={"enum": ["직접", "관련", "없음"]})
    answer = call("compare", {
        "role": result["role"], "duties": duties,
        "qualifications_for_context_only": supporting,
        "wrapped_lines": {t["line"]: t["context"] for t in tasks.values() if "context" in t},
        "profiles": comparison_profiles(profiles) if profiles else versions,
    }, record(**{role: pair for role in ROLES}, choice={"enum": [*ROLES, UNKNOWN]}))
    apply_resume(result, lines, tasks, review, versions, answer)
    result["compared_sections"] = sorted(set().union(*(profiles[r] for r in ROLES))) if profiles else []
    if supporting:
        result["work_requirements"] = [
            {"line": n, "quote": lines[n-1], "group": supporting[n]["group"]} for n in sorted(supporting)
        ]
    return answer


def verified_nested_body(part, lines, tasks):
    """Allow deterministic recovery only for fully covered duties and explicit open criteria."""
    if not part or not part.get("nested_duties"):
        return False
    start, end = part["detail_start"], part["detail_end"]
    if {t["line"] for t in tasks.values() if t["group"] == "duties"} != set(range(start+1, end+1)):
        return False
    compact = [re.sub(r"[\s✓•ㆍ*-]", "", line) for line in lines]
    return (start == 11 and compact[2] == "경력" and policy.open_qualification(compact[3])
            and compact[4] == "학력" and compact[5] in ("학력무관", "학력무관(예정자가능)")
            and compact[6] in ("근무형태", "고용형태") and compact[7] == "정규직"
            and compact[8] == "근무지역" and compact[9].startswith("서울")
            and compact[end:end+1] in (["자격요건"], ["지원자격"])
            and compact[end+3:end+4] == ["근무조건"]
            and compact[end+1].startswith("경력무관") and compact[end+2].startswith("학력무관")
            and all(policy.open_qualification(line) for line in lines[end+1:end+3])
            and not any(re.search("필수|요건|지원자격|경력|학력|우대", s) for s in compact[end+4:]))


def verified_junior_body(lines, tasks, education):
    """Check every duty and qualification against a bounded single-position section."""
    if not any(row.get("related_work") for row in tasks.values()) or any(
            row["group"] == "additional" and not row.get("preparation") for row in tasks.values()):
        return False
    compact = [re.sub(r"[\s📋•ㆍ*-]", "", s) for s in lines]
    work = [i for i, s in enumerate(compact) if s in ("주요업무", "담당업무")]
    quals = [i for i, s in enumerate(compact) if s in ("자격요건", "지원자격")]
    if len(work) != 1 or len(quals) != 1 or work[0] >= quals[0]:
        return False
    end = next((i for i, s in enumerate(compact) if s.endswith("근무조건")), None)
    if not end or end <= quals[0]+1 or end+1 >= len(lines):
        return False
    if any(re.search(r"필수|지원조건|지원요건|경력\s*\d+\s*년|자격증(?!\s*취득\s*지원)|상세\s*링크|"
                     r"경력자|보유자|경험자|자격조건|필요역량|지원대상", s) for s in compact):
        return False
    duty_lines = {t["line"] for t in tasks.values() if t["group"] == "duties"}
    if duty_lines != set(range(work[0]+2, quals[0]+1)):
        return False
    block = compact[quals[0]+1:end]
    if "우대사항" in block:
        block = block[:block.index("우대사항")]
    if not block or not all(policy.open_qualification(s) for s in block):
        return False
    return (any("신입" in s for s in block)
            and not any(r["group"] == "required" and r["final"] != "충족" for r in education)
            and (any("학력무관" in s for s in block)
                 or any(r["group"] == "required" and r["final"] == "충족" for r in education)))


def open_role_body(lines, tasks):
    # A missing required list is meaningful only between recognizable sections.
    section = None
    duty_lines = {t["line"] for t in tasks.values() if t["group"] == "duties"}
    table_duties = {t["line"] for t in tasks.values() if t.get("table_column") == "duties"}
    seen_work = closed = False
    pending_qualification = False
    for n, line in enumerate(lines, 1):
        compact = re.sub(r"\s", "", line)
        heading = re.sub("[^가-힣]", "", compact)
        if re.search(r"(?:자격|요건|지원조건|직무별).*(?:링크|홈페이지|상세페이지|별도확인|참조)|"
                     r"(?:링크|홈페이지).*(?:자격|요건)|본문생략|이하생략", compact):
            return False
        if "필수" in compact and not re.search(r"이력서|제출|포트폴리오|서류", compact) and not policy.open_qualification(line):
            return False
        if pending_qualification and compact:
            if not policy.open_qualification(line):
                return False
            pending_qualification = False
        if re.match(r"(?:자격요건|지원자격|자격조건|필요요건|지원조건).+", heading):
            return False
        if heading in ("자격요건", "지원자격", "자격조건", "필요요건", "지원조건"):
            pending_qualification = True
            section = "required"
        elif heading in ("주요업무", "담당업무", "업무내용", "수행업무"):
            section = "duties"
        elif heading in ("우대사항", "우대요건", "우대조건"):
            section = "preferred"
        elif re.match(r"근무조건|접수기간|채용절차|전형절차|지원방법|접수방법|지원안내|제출서류", heading):
            section = "end"
            closed |= seen_work and n < len(lines)
        elif section == "required" and compact and not policy.open_qualification(line):
            return False
        elif n in table_duties or (section == "duties" and n in duty_lines):
            seen_work = True
        elif section == "preferred" and n in duty_lines:
            return False
    return closed and not pending_qualification


def supported_duty(tasks, entries):
    for task in tasks.values():
        if (task["group"] != "duties" or task.get("section_label") or task.get("work_gap")
                or not task.get("experience_ids") or task["final"] == "미충족"
                or policy.open_qualification(task["part"]) or "우대" in task["quote"]):
            continue
        if task.get("related_work"):
            return task["related_work"]
        if task.get("related_operations"):
            return "시스템 운영·오류 대응 경험 (해당 장비 구축·유지보수는 확인 필요)"
        if task["final"] == "충족":
            return task["part"].lstrip(" -•ㆍ*")
        # A concrete subtask may match even when the model deferred the entire duty.
        words = terms(task["part"]) - {"업무", "담당", "수행"}
        if (len(words) >= 3 and words & {"수집", "정제", "적재", "구축", "개발", "배포", "운영", "자동화", "시각화"}
                and any(words <= terms(text) for text in policy.grouped_evidence(task, entries).values())):
            return task["part"]


def build_prediction(posting, lines, tasks, entries, selected, documents, review, versions, junior,
                     *, extraction_failed=False):
    skipped = check_sections(posting, lines)
    tenure = policy.seniority(lines, entries)
    education = policy.education_checks(lines, entries)
    for row in education:
        for ref in row["ids"]:
            selected[ref] = lookup(entries, ref)
    # Use the validated school record if the model cited a work period for a degree.
    for task in tasks.values():
        if (task["group"] == "required" and task["final"] == UNKNOWN
                and re.fullmatch(r"[\s•ㆍ*-]*대학\s*졸업\s*\(2,\s*3년(?:제)?\)\s*이상(?:,\s*졸업\s*예정자\s*지원\s*가능)?",
                                 task["part"])):
            refs = [i for i, item in enumerate(entries, 1)
                    if any(s["section"] == "education" for s in item["sources"])
                    and policy.degree_result(task["part"], [item["text"]]) == "충족"]
            if refs:
                selected.update({i: entries[i-1] for i in refs})
                task.update(ids=refs, final="충족", flags=["학력 원문 대조"])
    for task in tasks.values():
        if task["group"] in ("required", "preferred"):
            policy.check_major(task, entries, selected)
    policy.review_capabilities(tasks, lines, entries, selected)
    if junior:
        policy.related_junior_work(tasks, entries, selected)
    policy.review_entry_requirements(tasks, lines, entries, junior=junior)
    queue = policy.summarize(tasks, skipped, documents, tenure, lines, education)
    result = {
        **posting,
        **review,
        "levels": {k: v["final"] for k, v in tasks.items()},
        "checks": [row["quote"] for row in queue[policy.REQUIRED]],
        "review_queue": queue,
        "tenure_checks": tenure,
        "education_checks": education,
        "documents": documents["explicit"],
    }
    complete = duty = None
    if all(policy.open_qualification(t["part"]) for t in tasks.values() if t["group"] == "required"):
        complete = (not any(r["group"] != "notice" for r in skipped) and open_role_body(lines, tasks)
                    and (not extraction_failed or (junior and verified_junior_body(lines, tasks, education))))
        if complete and not any(t.get("table_column") for t in tasks.values()):
            duty = supported_duty(tasks, entries)
    result["decision"] = policy.application_opinion(
        review["decision"], tasks, tenure, queue, education, entry_allowed=junior,
        related_duty=duty, source_complete=complete
    )
    if duty and result["decision"] == "검토 후 지원":
        result["entry_review"] = f"관련 업무 · {duty} | 별도 필수 역량 기재 없음 · 나머지 업무와 우대사항 확인"
    elif review["decision"] != "지원" and result["decision"] == "검토 후 지원":
        result["entry_review"] = ("신입 지원 가능 · 필수 요건 근거와 남은 확인 사항을 검토하세요." if junior else
                                  "경력 연수 무관 · 업무 근거와 개인 확인 사항을 검토하세요."
                                  if any(re.search(r"경력\s*\(연수\s*무관\)", t["part"]) for t in tasks.values()) else
                                  "동등 역량을 허용하는 공고 · 개발 경험과 제출 요건을 확인하세요.")
    if review["decision"] == "비추천" and result["decision"] == "보류":
        result["hold_reason"] = "필수 요건에 연결된 실무 근거와 모델 비추천 의견이 달라 관련 경력 확인 필요"
    if result["decision"] == "보류" and any(t.get("work_gap") for t in tasks.values()):
        missing = list(dict.fromkeys(t["work_scope"] for t in tasks.values()
                                     if t.get("work_scope") and t.get("work_gap")
                                     and t["group"] in ("duties", "required")))
        if missing:
            result["hold_reason"] = "수행 경험 확인 필요 · " + ", ".join(missing)
    if result["decision"] == "보류" and any(t.get("training_check") for t in tasks.values()):
        result["hold_reason"] = "지원 전 교육 이수 여부 확인"
    # Unverified free text stays in raw_review. Display source excerpts instead.
    if result["decision"] == "보류" and not any(t["group"] == "required" for t in tasks.values()):
        if all(any(re.search(field + r"\s*무관", line) for line in lines) for field in ("경력", "학력")):
            result["hold_reason"] = "경력·학력 무관 · 담당 업무와 이력서의 관련성 확인"
            result["checks"].append(result["hold_reason"])
    notice = conversion_notice("\n".join(lines))
    if notice:
        result["employment_review"] = notice
        result["decision"] = "보류"
        result.pop("entry_review", None)
        result["hold_reason"] = "고용형태 확인 · " + notice
        result["checks"].append(result["hold_reason"])
    apply_resume(result, lines, tasks, review, versions)
    for task in tasks.values():
        if task["review_needed"]:
            for ref in task["candidates"]:
                selected[ref] = lookup(entries, ref)
    result["unassessed"] = [row for row in skipped if row["group"] != "notice"]
    evidence = {"conditions": tasks, "references": selected, "submission": documents}
    return result, evidence


def compare_reference(job, result, posting):
    comparison = {}
    for group, expected in job.get("reference", {}).items():
        actual = result[group] if group == "documents" else [m["line"] for m in result[group]]
        comparison[group] = {
            "missing": sorted(set(expected) - set(actual)),
            "extra": sorted(set(actual) - set(expected)),
        }
    if "documents" in job.get("reference", {}):
        expected = set(job["reference"]["documents"])
        comparison["model_documents_missing"] = sorted(expected - set(posting["documents"]))
    manual = job.get("manual", {})
    if "resume" in manual:
        comparison["same_resume"] = manual["resume"] == result["recommendation"]
    return comparison


def analyze(job, profiles, folder, experience_map=None, *, profile_info=None):
    lines = job["text"].splitlines()
    if not job["text"].strip():
        raise ValueError("Empty posting")
    parts = role_parts(job)
    issue = source_issue(lines, parts)
    if issue:
        raise ValueError(issue)
    if parts:
        report = analyze_roles(job, parts, profiles, experience_map, profile_info)
    else:
        report = analyze_single(job, profiles, experience_map, profile_info)
    return save_analysis(report, folder)


def analyze_roles(job, parts, profiles, experience_map, profile_info):
    # Each model call sees a single position. Only the parent is a database revision.
    started = time.perf_counter()
    predictions, evidence, traces = [], {}, {}
    for part in parts:
        name = part["role"]
        child = dict(job, text=part["text"], role=name)
        child.pop("reference", None)
        child.pop("manual", None)
        report = analyze_single(child, profiles, experience_map, profile_info, part)
        pred = report["prediction"]
        pred["role"] = name
        pred["source_lines"] = [part["start"], part["end"]]
        block = recommendation_block(part)
        if block:
            pred["decision"] = "비추천"
            pred["checks"].append(block)
            pred["exclusion"] = block
        elif part["linked_duties_only"] and not policy.fails_minimum(
                pred.get("tenure_checks", ()), pred.get("education_checks", ())):
            pred["decision"] = "보류"
            pred["hold_reason"] = "본문에 직무별 자격요건이 없어 상세 링크 확인 필요"
            pred["checks"].append(pred["hold_reason"])
        predictions.append(pred)
        evidence[name] = report["evidence"]
        traces[name] = {k: report[k] for k in (
            "stages", "raw_extraction", "raw_review", "raw_comparison", "extraction_fallback", "restored_lines", "other_track"
        ) if k in report}
        traces[name]["text"] = part["text"]

    decisions = [p["decision"] for p in predictions]
    best = next(d for d in ("지원", "검토 후 지원", "보류", "비추천") if d in decisions)
    choices = {p["recommendation"] for p in predictions if p["decision"] in ("지원", "검토 후 지원")}
    return {
        "source": job, "model": MODEL, "profile": report["profile"], "prompts": PROMPTS,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "prediction": {"decision": best, "recommendation": next(iter(choices)) if len(choices) == 1 else UNKNOWN,
                       "roles": predictions},
        "evidence": {"roles": evidence}, "role_analysis": traces,
        "review_status": "직무별 근거 적합성 검토 필요",
    }


def analyze_single(job, profiles, experience_map, profile_info, part=None):
    tracks = policy.qualification_tracks(job["text"].splitlines())
    if not tracks["경력"]:
        return analyze_track(job, profiles, experience_map, profile_info, part)
    # Both routes use the same source offsets. Never join qualifications across routes.
    reports = {}
    for name, other in (("신입", "경력"), ("경력", "신입")):
        reports[name] = analyze_track(job, profiles, experience_map, profile_info, part,
                                      track=name, excluded=tracks[other],
                                      extraction=reports.get("신입", {}).get("raw_extraction"))
    priority = ("지원", "검토 후 지원", "보류", "비추천")
    best = min(reports, key=lambda name: priority.index(reports[name]["prediction"]["decision"]))
    report = reports[best]
    prediction = report["prediction"]
    prediction["selected_track"] = best
    prediction["track_decisions"] = {
        name: {"decision": item["prediction"]["decision"], "lines": sorted(tracks[name]),
               "checks": item["prediction"]["checks"]}
        for name, item in reports.items()
    }
    report["elapsed_seconds"] = round(sum(item["elapsed_seconds"] for item in reports.values()), 3)
    report["other_track"] = next(item for name, item in reports.items() if name != best)
    return report


def analyze_track(job, profiles, experience_map, profile_info, part, *, track=None, excluded=(), extraction=None):
    lines = job["text"].splitlines()
    junior = policy.entry_allowed(lines) if track is None else track == "신입"
    entries, versions = catalog(profiles)
    policy.attach_spans(entries, experience_map)
    timings = {}

    def call(stage, payload, schema):
        start = time.perf_counter()
        value, metrics = generate(stage, payload, schema)
        timings[stage] = {"seconds": round(time.perf_counter() - start, 3), "ollama": metrics}
        return value

    start = time.perf_counter()
    stage = "extract"
    try:
        if extraction is None:
            posting = call("extract", {"posting": dict(enumerate(lines, 1))}, EXTRACT)
        else:
            posting = extraction
            timings["extract"] = {"seconds": 0, "ollama": {"cached": True}}
        stage = "source"
        field_lines = {field: posting[field] for field in ("company", "role", "deadline")}
        raw_extraction = dict(posting)
        posting = dict(posting)
        fallback = not any(posting[group] for group in (*GROUPS, "duties"))
        if fallback:
            posting.update({group: [] for group in GROUPS})
            recover_sections(posting, lines)
        for field, n in field_lines.items():
            posting[field] = UNKNOWN if type(n) is int and n == 0 else lookup(lines, n)
        restored = []
        if part:
            # The validated row title is authoritative, even if the model returned a career label.
            posting["role"] = part["role"]
            posting["company"] = lines[0]
            posting.update({g: list(posting[g]) for g in (*GROUPS, "duties")})
            restored = restore_role_sections(posting, lines, part)
        else:
            title = job.get("role")
            if (title and title in lines and
                    (posting["role"] == UNKNOWN or re.fullmatch(
                        r"(?:경력|신입)[\s·/년수무관경력신입포함제외()0-9~↑↓]*", posting["role"]
                    ))):
                posting["role"] = title
            # Preserve raw extraction while sending omitted qualifications through matching.
            posting.update({g: list(posting[g]) for g in (*GROUPS, "duties")})
            restored.extend(restore_explicit_sections(posting, lines))
            for row in check_sections(posting, lines):
                if row["group"] == "notice":
                    continue
                posting[row["group"]].append({"line": row["line"], "parts": [row["quote"]]})
                if row["line"] not in restored:
                    restored.append(row["line"])
        # Hide the other track from all downstream checks, including degree and tenure.
        lines = ["" if n in excluded else line for n, line in enumerate(lines, 1)]
        if excluded:
            for group in (*GROUPS, "duties"):
                posting[group] = [row for row in posting[group] if row["line"] not in excluded]
            restored = [n for n in restored if n not in excluded]
            seen = {row["line"] for group in (*GROUPS, "duties") for row in posting[group]}
            for n in sorted(policy.qualification_tracks(job["text"].splitlines())[track] - seen):
                target = "preferred" if "우대" in lines[n-1].split("(")[0] and "필수" not in lines[n-1] else "required"
                posting[target].append({"line": n, "parts": [lines[n-1]]})
                restored.append(n)
        columns = stack_columns(lines, source_paths(job)) if not part and any(
            re.fullmatch(r"(?:테크|기술)\s*스택|근무\s*부서", line) for line in lines) else {}
        if columns:
            for group in (*GROUPS, "duties"):
                posting[group] = [r for r in posting[group] if r["line"] not in columns]
            for n, group in columns.items():
                if group == "department":
                    continue
                posting[group].append({"line": n, "parts": [lines[n-1]]})
        spans = work_context(posting, lines)
        tasks = split_conditions(posting, lines)
        for task in tasks.values():
            if task["line"] in columns:
                task["group"] = columns[task["line"]]
                task["table_column"] = task["group"]
            if policy.preparation_only(task["quote"]):
                task["group"] = "additional"
                task["preparation"] = True
        for task in tasks.values():
            n = task["line"]
            if (task["group"] == "duties" and n < len(lines)
                    and re.fullmatch(r"[가-힣 ]{2,18}", lines[n-1])
                    and len(lines[n]) > len(lines[n-1]) * 2
                    and lines[n].rstrip().endswith(("합니다.", "니다.", "해요."))):
                task["section_label"] = True
            if task["line"] in spans:
                a, b = spans[task["line"]]
                task["context"] = " ".join(lines[a-1:b])
                task["context_lines"] = [a, b]
        grouped = {group: {} for group in (*GROUPS, "duties")}
        for task in tasks.values():
            grouped[task["group"]].setdefault(task["line"], []).append(task["part"])
        for group, rows in grouped.items():
            posting[group] = [{"line": n, "parts": parts} for n, parts in rows.items()]
        documents = submission_review(lines, posting["documents"])
        stage = "match"
        selected = match_evidence(call, tasks, entries)
        stage = "review"
        review = review_matches(call, posting, tasks, selected, junior, documents)
        stage = "validate"
        validate_review(review, tasks, selected, entries)
        recovered = fallback and verified_nested_body(part, lines, tasks)
        result, evidence = build_prediction(
            posting, lines, tasks, entries, selected, documents, review, versions, junior,
            extraction_failed=(fallback and not recovered) or bool(part and part["linked_duties_only"]),
        )
        stage = "compare"
        compared = compare_duties(call, result, lines, tasks, review, versions, profiles)
        elapsed = round(time.perf_counter() - start, 3)
    except (ValueError, KeyError, IndexError, RuntimeError, ConnectionError, TimeoutError, HTTPError) as exc:
        exc.stage = stage
        raise
    comparison = compare_reference(job, result, posting)
    inputs = json.dumps([profiles, experience_map], ensure_ascii=False, separators=(",", ":"))
    profile = {
        **(profile_info or {"kind": "custom", "resume_sha256": None}),
        "input_sha256": hashlib.sha256(inputs.encode("utf-8")).hexdigest(),
    }
    report = {
        "profile": profile,
        "source": job,
        "prompts": PROMPTS,
        "model": MODEL,
        "elapsed_seconds": elapsed,
        "stages": timings,
        "raw_extraction": raw_extraction,
        "raw_review": review,
        "prediction": result,
        "evidence": evidence,
        "comparison": comparison,
        "review_status": "근거 적합성 검토 필요",
    }
    if len(review["reason"]) >= 160 and not re.search(r"[.!?。]$", review["reason"]):
        report["review_status"] += " · 내부 사유 잘림 의심"
    if compared:
        report["raw_comparison"] = compared
    if restored:
        report["restored_lines"] = restored
    if fallback:
        report["extraction_fallback"] = ("직무별 업무 전체 복원 · 공통 경력·학력 무관 확인" if recovered else
                                         "업무·요건 글머리표 복원 · 자격요건 직접 확인 필요")
    return report


def save_analysis(report, folder):
    job = report["source"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    if (
        job.get("platform") in job_store.SITES
        and folder == DATA / "results" / job["platform"] / job["id"]
    ):
        with job_store.database(DATA) as db:
            job_store.save_report(db, path)
    return path


def reserved(key):
    split_file = DATA / "evaluation_split.json"
    if split_file.exists():
        split = json.loads(split_file.read_text(encoding="utf-8-sig"))
        return key in {str(row['id']) for row in split['holdout']}
    return False


def load_posting(key, platform):
    """Check evaluation and application state before loading profiles or running a model."""
    if reserved(key):
        raise ValueError("Reserved for final evaluation")

    if platform or (DATA / "jobs.sqlite3").exists():
        identity = (platform or "saramin", key)
        with job_store.database(DATA) as db:
            item = job_store.current(db, identity)
            if platform and not item:
                source = DATA / "collected" / platform / f"{key}.json"
                job = json.loads(source.read_text(encoding="utf-8-sig"))
                if (job.get("platform"), job.get("id")) != identity:
                    raise ValueError("Collected posting identity mismatch")
                job_store.save_job(db, job)
                item = job_store.current(db, identity)
            if item:
                reason = job_store.blocked(item, job_store.now())
                if reason:
                    raise ValueError(reason + " 공고는 추천에서 제외합니다.")
                if platform:
                    return json.loads(item["source"])
    return json.loads((DATA / "postings" / f"{key}.json").read_text(encoding="utf-8-sig"))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("posting_id", type=int)
    parser.add_argument(
        "--platform",
        choices=job_store.SITES,
        help="Read a collected posting and keep platform results separate",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--profile",
        choices=("extended", "basic"),
        default="extended",
        help="Use the reviewed extended profile (default) or basic PDF profile for comparison",
    )
    group.add_argument(
        "--profile-v2",
        dest="profile",
        action="store_const",
        const="extended",
        help="Alias for --profile extended",
    )
    args = parser.parse_args(argv)
    key = str(args.posting_id)
    try:
        job = load_posting(key, args.platform)
        results = DATA / "results"
        if args.platform:
            results /= args.platform
        profiles, mapping, info = load_profile(args.profile)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    return analyze(job, profiles, results / key, mapping, profile_info=info)


if __name__ == "__main__":
    print(main())
