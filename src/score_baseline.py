"""Score saved one-pass outputs without rewriting predictions or re-running models."""
import json
from collections import Counter
from statistics import mean, median

if __package__:
    from .baseline_a import DATA, FORMAT, MODELS, OPTIONS, SYSTEM, digest, prepare, read
else:
    from baseline_a import DATA, FORMAT, MODELS, OPTIONS, SYSTEM, digest, prepare, read

GROUPS = ("required", "preferred", "documents")


def conforms(value, spec):
    kind = spec["type"]
    if kind == "object":
        return (isinstance(value, dict) and value.keys() == spec["properties"].keys()
                and all(conforms(value[k], child) for k, child in spec["properties"].items()))
    if kind == "array":
        return (isinstance(value, list) and len(value) <= spec["maxItems"]
                and all(conforms(item, spec["items"]) for item in value))
    if kind == "integer":
        return type(value) is int
    return isinstance(value, str) and ("enum" not in spec or value in spec["enum"])


def counts(expected, actual):
    hit = len(set(expected) & set(actual))
    return [hit, len(actual) - hit, len(expected) - hit]


def rates(rows):
    tp, fp, fn = (sum(values) for values in zip(*rows))
    return {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None}


def parse(result):
    if result.get("status") != 200:
        return {}, {}, "transport"
    reply = json.loads(result["raw"])
    if reply.get("model") != result["model"]:
        raise ValueError("Response model mismatch")
    if reply.get("done_reason") != "stop":
        return reply, {}, reply.get("done_reason", "incomplete")
    try:
        prediction = json.loads(reply["response"])
    except (KeyError, json.JSONDecodeError):
        return reply, {}, "invalid_json"
    if not conforms(prediction, FORMAT):
        return reply, {}, "invalid_schema"
    return reply, prediction, "ok"


def score(result, job, rubric):
    key = result["id"]
    reply, prediction, status = parse(result)
    deadline, target, supporting = rubric["items"][key]
    ref = job["reference"]
    if target not in ref["required"]:
        raise ValueError("Probe not found in source labels")
    row = {"id": key, "status": status, "seconds": result["seconds"],
           "tenure_gap": key in rubric["minimum_fail"], "positive": bool(supporting),
           "decision": prediction.get("decision"), "resume": prediction.get("resume")}
    for field in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration",
                  "prompt_eval_count", "eval_count"):
        row[field] = reply.get(field, 0)
    for field, expected in (("company", 1), ("role", 2), ("deadline", deadline)):
        row[field] = prediction.get(field) == expected
    for group in GROUPS:
        expected = ref[group]
        values = prediction.get(group, [])
        if group != "documents":
            values = [v["line"] for v in values]
        row[group] = counts(expected, values)
    items = [v for g in GROUPS[:2] for v in prediction.get(g, [])]
    row["bad_sources"] = sum(not 1 <= v["line"] <= len(job["text"].splitlines()) for v in items)
    row["bad_refs"] = sum(not 1 <= n <= 48 for v in items for n in v["refs"])
    row["unreferenced_full"] = sum(v["level"] == "충족" and not any(1 <= n <= 48 for n in v["refs"])
                                    for v in items)
    hits = [v for v in items if v["line"] == target]
    row["probe_line"] = target
    row["probe"] = "missing"
    if len(hits) > 1:
        row["probe"] = "ambiguous"
    elif hits:
        item = hits[0]
        row["level"] = item["level"]
        row["refs"] = item["refs"]
        if supporting:
            row["probe"] = ("under" if item["level"] != "충족" else
                            "supported" if set(supporting).intersection(item["refs"]) else "wrong_source")
        else:
            row["probe"] = "over" if item["level"] == "충족" else "cautious"
    return row


def summarize(rows):
    valid = [r for r in rows if r["status"] == "ok"]
    out = {"results": dict(Counter(r["status"] for r in rows)),
           "decisions": dict(Counter(r["decision"] for r in valid)),
           "tenure": dict(Counter(r["decision"] for r in valid if r["tenure_gap"])),
           "resume": dict(Counter(r["resume"] for r in valid)),
           "probes": dict(Counter(r["probe"] for r in rows)),
           "positive": dict(Counter(r["probe"] for r in rows if r["positive"])),
           "negative": dict(Counter(r["probe"] for r in rows if not r["positive"]))}
    for g in GROUPS:
        out[g] = rates([r[g] for r in rows])
    out["combined"] = rates([r[g] for r in rows for g in GROUPS[:2]])
    out["valid_combined"] = rates([r[g] for r in valid for g in GROUPS[:2]]) if valid else None
    for name in ("company", "role", "deadline", "bad_sources", "bad_refs", "unreferenced_full"):
        out[name] = sum(r[name] for r in rows)
    out["mean_s"] = mean(r["seconds"] for r in rows)
    out["median_s"] = median(r["seconds"] for r in rows)
    out["valid_mean_s"] = mean(r["seconds"] for r in valid) if valid else None
    out["load_mean_s"] = mean(r["load_duration"] for r in rows) / 1e9
    out["inference_mean_s"] = mean(r["prompt_eval_duration"] + r["eval_duration"] for r in rows) / 1e9
    tokens = sum(r["eval_count"] for r in rows)
    duration = sum(r["eval_duration"] for r in rows)
    out["generated_tps"] = tokens * 1e9 / duration if duration else None
    out["input_tokens"] = sum(r["prompt_eval_count"] for r in rows)
    out["output_tokens"] = tokens
    return out


def evaluate(root):
    manifest = read(root / "manifest.json")
    prompts = prepare()
    rubric = read(DATA / "experiments/single_pass_rubric.json")
    if (manifest["format"] != FORMAT or manifest["system"] != SYSTEM or manifest["options"] != OPTIONS
            or set(prompts) != set(rubric["items"])):
        raise ValueError("Unexpected evaluation settings")
    results = {}
    for model in MODELS:
        folder = root / model.replace(":", "_")
        rows = []
        if {p.stem for p in folder.glob("[0-9]*.json")} != set(prompts):
            raise ValueError(f"{model}: incomplete or extra inputs")
        for key, prompt in prompts.items():
            result = read(folder / (key + ".json"))
            if (result["id"] != key or result["model"] != model or result["prompt_hash"] != digest(prompt)
                    or result["prompt_hash"] != manifest["prompt_hashes"][key]):
                raise ValueError("Input mismatch")
            rows.append(score(result, read(DATA / "postings" / (key + ".json")), rubric))
        resident = read(folder / "resident.json")
        if resident and resident[0]["digest"] != manifest["models"][model]:
            raise ValueError("Model changed")
        results[model] = {"summary": summarize(rows), "rows": rows,
                          "resident": resident, "rubric_hash": digest(rubric)}
    return results


if __name__ == "__main__":
    root = DATA / "experiments/single_pass"
    report = evaluate(root)
    (root / "scores.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    for model, data in report.items():
        print(model, data["summary"]["results"], data["summary"]["combined"])
