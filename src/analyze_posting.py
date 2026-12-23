"""Compare one local job posting with two reviewed profiles via local Ollama."""

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

if not __package__:  # Keep direct script execution compatible with module imports.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import job_store
from src.analysis import review_policy as policy
from src.analysis.roles import needs_split, split_roles, recommendation_block, restore_role_sections
from src.analysis.conditions import (
    GROUPS,
    UNKNOWN,
    assess,
    check_sections,
    contains_term,
    grounded_refs,
    lookup,
    recover_sections,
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


def review_matches(call, posting, tasks, selected, versions, documents):
    review_schema = record(
        levels=record(**{key: LEVEL for key in tasks}),
        decision={"enum": ["지원", "보류", "비추천"]},
        recommendation={"enum": [*ROLES, UNKNOWN]},
        reason={**TEXT, "maxLength": 160},
    )
    compact = {
        k: {name: t[name] for name in ("part", "logic", "ids", "level")} for k, t in tasks.items()
    }
    review = call(
        "review",
        {
            "role": posting["role"],
            "conditions": compact,
            "evidence": {n: e["text"] for n, e in selected.items()},
            "versions": versions,
            "submission": documents["context"],
        },
        review_schema,
    )
    return review


def validate_review(review, tasks, selected, entries):
    if (
        review["levels"].keys() != tasks.keys()
        or review["recommendation"] not in (*ROLES, UNKNOWN)
        or not review["reason"].strip()
        or review["decision"] not in ("지원", "보류", "비추천")
    ):
        raise ValueError("Incomplete review")
    for key, task in tasks.items():
        level = review["levels"][key]
        if level not in LEVEL["enum"]:
            raise ValueError("Invalid review level")
        texts = [selected[ref]["text"] for ref in task["ids"]]
        text = "\n".join(texts)
        task["missing_terms"] = sorted(w for w in terms(task["part"]) if not contains_term(w, text))
        task["final"] = assess(task, text, level)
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


def role_parts(job):
    lines = job["text"].splitlines()
    if not needs_split(lines):
        return []
    paths = ()
    number = str(job.get("id", ""))
    if job.get("platform") == "saramin" and number.isdigit():
        paths = sorted((DATA / "discovery/sources").glob("*/" + number + ".html"), reverse=True)
    return split_roles(lines, paths)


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


def build_prediction(posting, lines, tasks, entries, selected, documents, review, versions):
    skipped = check_sections(posting, lines)
    tenure = policy.seniority(lines, entries)
    education = policy.education_checks(lines, entries)
    for row in education:
        for ref in row["ids"]:
            selected[ref] = lookup(entries, ref)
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
    result["decision"] = policy.application_opinion(review["decision"], tasks, tenure, queue)
    # Unverified free text stays in raw_review. Display source excerpts instead.
    result["reason"] = version_reason(review["recommendation"], versions)
    for task in tasks.values():
        if task["review_needed"]:
            for ref in task["candidates"]:
                selected[ref] = lookup(entries, ref)
    result["unassessed"] = skipped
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
        elif part["linked_duties_only"]:
            if pred["decision"] != "비추천":
                pred["decision"] = "보류"
            pred["hold_reason"] = "본문에 직무별 자격요건이 없어 상세 링크 확인 필요"
            pred["checks"].append(pred["hold_reason"])
        predictions.append(pred)
        evidence[name] = report["evidence"]
        traces[name] = {k: report[k] for k in (
            "stages", "raw_extraction", "raw_review", "extraction_fallback", "restored_lines"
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
    lines = job["text"].splitlines()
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
        posting = call("extract", {"posting": dict(enumerate(lines, 1))}, EXTRACT)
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
        tasks = split_conditions(posting, lines)
        grouped = {group: {} for group in (*GROUPS, "duties")}
        for task in tasks.values():
            grouped[task["group"]].setdefault(task["line"], []).append(task["part"])
        for group, rows in grouped.items():
            posting[group] = [{"line": n, "parts": parts} for n, parts in rows.items()]
        documents = submission_review(lines, posting["documents"])
        stage = "match"
        selected = match_evidence(call, tasks, entries)
        stage = "review"
        review = review_matches(call, posting, tasks, selected, versions, documents)
        elapsed = round(time.perf_counter() - start, 3)
        stage = "validate"
        validate_review(review, tasks, selected, entries)
        result, evidence = build_prediction(
            posting, lines, tasks, entries, selected, documents, review, versions
        )
    except (ValueError, KeyError, IndexError, RuntimeError, ConnectionError, TimeoutError) as exc:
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
    if restored:
        report["restored_lines"] = restored
    if fallback:
        report["extraction_fallback"] = "업무·요건 글머리표 복원 · 자격요건 직접 확인 필요"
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
