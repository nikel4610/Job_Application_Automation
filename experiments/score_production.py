"""Score frozen, single-position validation excerpts without model calls."""
import json
import statistics
from collections import Counter, defaultdict

from experiments import production_comparison as run

read = run.base.read
GROUPS = ("required", "preferred", "additional", "duties")
YES = {"지원", "검토 후 지원"}


def ratio(a, b):
    return a / b if b else None


def binary(tp, predicted, expected):
    return dict(tp=tp, fp=predicted-tp, fn=expected-tp, precision=ratio(tp, predicted),
                recall=ratio(tp, expected), f1=ratio(2*tp, predicted+expected))


def source_rows(gold):
    result, aliases = {}, {}
    for group in GROUPS:
        for item in gold.get(group, []):
            n = item["line"]
            if n in result:
                raise ValueError("Multiple gold units on one line")
            result[n] = dict(item, group=group)
            for line in range(n, item.get("end", n)+1):
                aliases[line] = n
    return result, aliases


def extraction(data, aliases):
    # One numbered source bullet per item. Collapse its continuation only once.
    rows = Counter()
    for group in GROUPS:
        seen = set()
        for item in data.get(group, []):
            n = item["line"]
            parent = aliases.get(n, n)
            if parent == n or parent not in seen or n in seen:
                rows[group, parent] += 1
            seen.add(n)
    return rows


def evaluate(gold, report, raw=False):
    expected, aliases = source_rows(gold)
    pred = report.get("prediction", {})
    review = report.get("raw_review", {})
    doc = report.get("raw_comparison", {}) or {}
    decision = (review if raw else pred).get("decision", "실패")
    resume = doc.get("choice", "미호출") if raw else pred.get("recommendation", "실패")
    data = report.get("raw_extraction", {}) if raw else pred
    rows = extraction(data, aliases)
    correct = {(t["group"], n) for n, t in expected.items()}
    valid = correct.intersection(rows)
    stats = Counter(
        expected=int(gold["decision"] in YES), predicted=int(decision in YES),
        tp=int(gold["decision"] in YES and decision in YES),
        decision_exact=int(decision == gold["decision"]),
        req_gold=len(gold["required"]), req_pred=sum(v for (g, _), v in rows.items() if g == "required"),
        req_ok=sum(g == "required" for g, _ in valid),
        pref_gold=len(gold["preferred"]), pref_pred=sum(v for (g, _), v in rows.items() if g == "preferred"),
        pref_ok=sum(g == "preferred" for g, _ in valid),
        classified=len(valid), gold=len(expected), compare_calls=int(bool(doc)),
        resume_ok=int(resume == gold["resume"]), resume_check=int(resume == "확인 필요"),
        resume_named=int(gold["resume"] != "확인 필요"),
        named_ok=int(resume == gold["resume"] and resume != "확인 필요"),
    )
    groups = defaultdict(list)
    for key, task in report.get("evidence", {}).get("conditions", {}).items():
        n = aliases.get(task["line"], task["line"])
        level = review.get("levels", {}).get(key) if raw else task["final"]
        groups[n].append((level, task["model_ids" if raw else "ids"]))
    details = []
    for n in sorted(set(expected) | set(groups)):
        t = expected.get(n, {})
        parts = groups[n]
        ids = sorted({i for _, refs in parts for i in refs})
        evidence = t.get("evidence", [])
        linked = any(set(combo) <= set(ids) for combo in evidence)
        full = bool(parts) and all(level == "충족" for level, _ in parts)
        actual = t.get("level") == "충족"
        stats.update(evidence_gold=int(bool(evidence)), evidence_ok=int(linked),
                     full=int(full), unsupported=int(full and not (actual and linked)),
                     full_gold=int(actual), full_missed=int(actual and not full),
                     level_ok=int(bool(parts) and all(level == t.get("level") for level, _ in parts)))
        details.append(dict(line=n, group=t.get("group"), gold=t.get("level"), parts=parts,
                            linked=linked, unsupported=full and not (actual and linked)))
    return dict(decision=decision, resume=resume, counts=stats, details=details,
                missed=sorted(correct-set(rows)), extra=sorted((rows-Counter(correct)).elements()))


def summarize(items):
    sums = Counter()
    for item in items:
        sums.update(item["counts"])
    s = sums
    return dict(n=len(items), counts=s, recommendation=binary(s["tp"], s["predicted"], s["expected"]),
                required=binary(s["req_ok"], s["req_pred"], s["req_gold"]),
                preferred=binary(s["pref_ok"], s["pref_pred"], s["pref_gold"]),
                classification=ratio(s["classified"], s["gold"]),
                evidence=ratio(s["evidence_ok"], s["evidence_gold"]),
                unsupported=ratio(s["unsupported"], s["full"]),
                missed_full=ratio(s["full_missed"], s["full_gold"]),
                resume=ratio(s["resume_ok"], len(items)))


def performance(cases):
    times = [x["seconds"] for x in cases]
    return dict(mean=statistics.mean(times), median=statistics.median(times), maximum=max(times),
                total=sum(times), failures=sum("error" in t for t in cases),
                peak_mib=list(map(max, zip(*(t["peak_mib"] for t in cases)))),
                **{k: sum(t[k] for t in cases) for k in ("load_s", "prompt_s", "decode_s", "calls",
                    "length", "invalid_json", "retries", "retried_cases", "recovered", "generated")})


def analyze(model, jobs, labels):
    cases = {}
    for key, job in jobs.items():
        folder = run.ROOT / "results" / model.replace(":", "_") / key
        status = read(folder / "status.json")
        measures = read(folder / "measurements.json")
        report = read(folder / status["report"]) if "report" in status else {}
        if report and (report["source"] != job or report["model"] != model or "role_analysis" in report):
            raise ValueError("Unexpected job, model, or multi-role output")
        if not status["unloaded"] or not measures["samples"]:
            raise ValueError("Missing measurements")
        calls = measures["calls"]
        retries = errors = 0
        for i, call in enumerate(calls):
            if call["model"] != model:
                raise ValueError("Unexpected call model")
            if call["done_reason"] == "length" and i+1 < len(calls):
                retries += 1
            try:
                json.loads(call["response"])
            except (ValueError, TypeError):
                errors += 1
        def seconds(field):
            return sum(x.get(field) or 0 for x in calls) / 1e9
        gold, = labels[key]
        cases[key] = dict(**status, peak_mib=measures["peak_mib"], initial_mib=measures["initial_mib"],
                          samples=measures["samples"], calls=len(calls), load_s=seconds("load_duration"),
                          prompt_s=seconds("prompt_eval_duration"), decode_s=seconds("eval_duration"),
                          length=sum(x["done_reason"] == "length" for x in calls),
                          invalid_json=errors, retries=retries, retried_cases=int(bool(retries)),
                          recovered=int(bool(retries and report)), generated=sum(x["eval_count"] or 0 for x in calls),
                          reason=measures.get("exception"), raw=evaluate(gold, report, True),
                          final=evaluate(gold, report), role=gold["role"], expected=gold["decision"],
                          expected_resume=gold["resume"])
    return dict(cases=cases, performance=performance(list(cases.values())),
                **{k: summarize([x[k] for x in cases.values()]) for k in ("raw", "final")})


def rank(item):
    model, result = item
    final, perf = result["final"], result["performance"]
    f1, unsupported = final["recommendation"]["f1"], final["unsupported"]
    return (1 if f1 is None else -f1, 2 if unsupported is None else unsupported,
            perf["failures"], perf["median"], model != run.app.MODEL, run.base.MODELS.index(model))


def main():
    jobs, _, _, _ = run.prepare()
    labels = read(run.ROOT / "gold.json")
    lock = read(run.ROOT / "lock.json")
    if lock["labels"] != run.base.digest(labels) or lock["manifest"] != run.base.digest(read(run.ROOT / "manifest.json")):
        raise ValueError("Frozen labels or manifest changed")
    results = {m: analyze(m, jobs, labels) for m in run.base.MODELS}
    order = [m for m, _ in sorted(results.items(), key=rank)]
    output = dict(order=order, models=results, lock=lock)
    path = run.ROOT / "scores.json"
    if not path.exists():
        run.save(path, output)
    if read(path) != json.loads(json.dumps(output)):
        raise ValueError("Existing scores differ")
    print(order)


if __name__ == "__main__":
    main()
