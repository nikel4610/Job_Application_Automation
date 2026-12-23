"""Score only the frozen validation set. python -m experiments.score_stages"""
import json
from collections import Counter, defaultdict
from statistics import mean

from experiments.stage_comparison import ROOT, app, base, shared_inputs
from experiments import score_baseline as score


def source_numbers(profiles):
    positions = defaultdict(list)
    rows = [r for role in app.ROLES for section in profiles[role].values() for r in section]
    for i, row in enumerate(rows, 1):
        positions[row["text"]].append(i)
    entries, _ = app.catalog(profiles)
    return {n: positions[e["text"]] for n, e in enumerate(entries, 1)}


def probe(tasks, line, accepted, sources, final):
    hits = [t for t in tasks.values() if t["line"] == line and t["group"] in app.GROUPS[:2]]
    if len(hits) != 1:
        return "ambiguous" if hits else "missing"
    task = hits[0]
    full = task["final" if final else "review_level"] == "충족"
    if not accepted:
        return "over" if full else "cautious"
    if not full:
        return "under"
    refs = {n for ref in task["ids"] for n in sources[ref]}
    return "supported" if refs.intersection(accepted) else "wrong_source"


def stage_row(report, job, target, accepted, sources, final):
    raw = report["raw_extraction"]
    view = report["prediction" if final else "raw_review"]
    row = {"decision": view["decision"], "probe": probe(
        report["evidence"]["conditions"], target, accepted, sources, final)}
    for group in score.GROUPS:
        actual = view["documents"] if final and group == "documents" else raw[group]
        lines = actual if group == "documents" else [item["line"] for item in actual]
        row[group] = score.counts(job["reference"][group], lines)
    return row


def evaluate():
    jobs, _ = shared_inputs()
    profiles = base.read(base.DATA / "profiles/resumes.json")
    sources = source_numbers(profiles)
    rubric = base.read(base.DATA / "experiments/single_pass_rubric.json")
    saved = base.read(ROOT / "manifest.json")
    if saved["inputs"] != base.digest(jobs) or saved["profiles"] != base.digest(profiles):
        raise ValueError("Inputs changed")
    results = {}
    for key, (job, extraction) in jobs.items():
        single = base.read(ROOT / "single" / app.MODEL.replace(":", "_") / (key + ".json"))
        if (single["id"], single["model"], single["prompt_hash"]) != (
                key, app.MODEL, base.digest(base.inputs(profiles, job))):
            raise ValueError(key)
        rows = {"single": score.score(single, job, rubric)}
        _, line, accepted = rubric["items"][key]
        for mode in ("plain", "assisted"):
            path, = (ROOT / mode / key).glob("*.json")
            report = base.read(path)
            if (report["raw_extraction"] != extraction or report["source"] != job
                    or report["model"] != app.MODEL or report["prompts"] != app.PROMPTS):
                raise ValueError(key)
            for final in (False, True):
                name = mode + ("_final" if final else "")
                rows[name] = stage_row(report, job, line, accepted, sources, final)
                rows[name]["seconds"] = report["elapsed_seconds"]
        results[key] = rows
    for name in next(iter(results.values())):
        rows = [v[name] for v in results.values()]
        print(name, Counter(r["probe"] for r in rows), Counter(r["decision"] for r in rows),
              Counter(results[k][name]["decision"] for k in rubric["minimum_fail"]),
              score.rates([r[g] for r in rows for g in score.GROUPS[:2]]),
              score.rates([r["documents"] for r in rows]), round(mean(r["seconds"] for r in rows), 2))
    (ROOT / "scores.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    evaluate()
