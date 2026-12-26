"""Read-only evaluation of validation reports, including missed multi-position jobs."""
import json
from collections import Counter
from copy import deepcopy

from experiments import recent_comparison as rc
from experiments import score_production as sc

ROOT = rc.ROOT
read = rc.read


def by_role(report, labels):
    if not report:
        return {}
    if "role_analysis" not in report:
        if len(labels) == 1:
            return {labels[0]["role"]: report}
        # Do not duplicate an unsplit judgment across different roles.
        return {}
    result = {}
    for pred in report["prediction"]["roles"]:
        name = pred["role"]
        child = report["role_analysis"][name]
        result[name] = dict(child, prediction=pred, evidence=report["evidence"]["roles"][name])
    if result.keys() - {g["role"] for g in labels}:
        raise ValueError("Unmatched predicted role")
    return result


def remap(report, job):
    """Resolve role-local lines back to the original source before grading."""
    if "text" not in report:
        return report
    report = deepcopy(report)
    lines = job["text"].splitlines()
    start, end = report["prediction"]["source_lines"]
    index = {}
    last = start
    for n, line in enumerate(report["text"].splitlines(), 1):
        if n <= 10:
            index[n] = n
            continue
        hits = [i for i in range(last + 1, end + 1) if lines[i-1] == line]
        if hits:
            last = index[n] = hits[0]
        else:
            common = [i for i, text in enumerate(lines, 1) if text == line and (i < start or i > end)]
            index[n] = common[0] if len(common) == 1 else -n
    for src in ("raw_extraction", "prediction"):
        for group in sc.GROUPS:
            for row in report[src].get(group, []):
                row["line"] = index[row["line"]]
    for row in report["evidence"]["conditions"].values():
        row["line"] = index[row["line"]]
    return report


def evaluate(gold, report, raw):
    result = sc.evaluate(gold, report, raw)
    rows = report.get("raw_extraction" if raw else "prediction", {})
    expected, aliases = sc.source_rows(gold)
    actual = sc.extraction(rows, aliases)
    duties = {n for n, t in expected.items() if t["group"] == "duties"}
    result["counts"].update(duty_gold=len(duties), duty_pred=sum(count for (g, _), count in actual.items()
                            if g == "duties"), duty_ok=sum(("duties", n) in actual for n in duties))
    return result


def metrics(folder, model, status):
    m = read(folder / "measurements.json")
    calls = m["calls"]
    if any(c["model"] != model for c in calls) or not status["unloaded"] or not m["samples"]:
        raise ValueError("Missing measurement")
    invalid = 0
    for call in calls:
        try:
            json.loads(call["response"])
        except (ValueError, TypeError):
            invalid += 1
    retries = sum(c["done_reason"] == "length" for c in calls[:-1])

    def duration(field):
        return sum(c[field] or 0 for c in calls) / 1e9

    return dict(**status, reason=m.get("exception"), calls=len(calls), peak_mib=m["peak_mib"],
                initial_mib=m["initial_mib"], samples=m["samples"], load_s=duration("load_duration"),
                prompt_s=duration("prompt_eval_duration"), decode_s=duration("eval_duration"),
                length=sum(c["done_reason"] == "length" for c in calls), invalid_json=invalid,
                retries=retries, retried_cases=int(bool(retries)), recovered=int(bool(retries and "report" in status)),
                generated=sum(c["eval_count"] or 0 for c in calls))


def aggregate(roles):
    result = sc.summarize(roles)
    counts = result["counts"]
    result["duties"] = sc.binary(counts["duty_ok"], counts["duty_pred"], counts["duty_gold"])
    return result


def analyze(model, jobs, gold):
    roles, postings = {}, {}
    directory = ROOT / "results" / model.replace(":", "_")
    for k, j in jobs.items():
        folder = directory / k
        status = read(folder / "status.json")
        report = read(folder / status["report"]) if "report" in status else {}
        if report and (report["source"] != j or report["model"] != model or report["profile"]["kind"] != "extended"):
            raise ValueError("Invalid source or model")
        children = by_role(report, gold[k])
        postings[k] = dict(**metrics(folder, model, status), expected=gold[k][0]["decision"],
                           decision=report.get("prediction", {}).get("decision", "실패"),
                           roles=len(children), expected_roles=len(gold[k]))
        for idx, label in enumerate(gold[k]):
            child = remap(children.get(label["role"], {}), j)
            roles[f"{k}.{idx}"] = dict(
                key=k, role=label["role"], expected=label["decision"], expected_resume=label["resume"],
                case=label["case"], missing=not child, raw=evaluate(label, child, True),
                final=evaluate(label, child, False))
    expected = {k for k, v in postings.items() if v["expected"] in sc.YES}
    predicted = {k for k, v in postings.items() if v["decision"] in sc.YES}
    return dict(cases=roles, postings=postings, performance=sc.performance(list(postings.values())),
                posting_score=sc.binary(len(expected & predicted), len(predicted), len(expected)),
                raw=aggregate([r["raw"] for r in roles.values()]), final=aggregate([r["final"] for r in roles.values()]),
                subsets={case: aggregate([r["final"] for r in roles.values() if r["case"] == case])
                         for case in ("기존 검토", "나머지")})


def main():
    jobs, gold, _ = rc.inputs()
    lock = read(ROOT / "lock.json")
    if lock["manifest"] != rc.digest(read(ROOT / "manifest.json")) or lock["labels"] != rc.digest(gold):
        raise ValueError("Benchmark changed")
    results = {m: analyze(m, jobs, gold) for m in rc.cmp.base.MODELS}
    order = [m for m, _ in sorted(results.items(), key=sc.rank)]
    output = dict(order=order, models=results, lock=lock)
    path = ROOT / "scores.json"
    if not path.exists():
        rc.cmp.save(path, output)
    if read(path) != json.loads(json.dumps(output)):
        raise ValueError("Scores differ")
    print(order)


if __name__ == "__main__":
    main()
