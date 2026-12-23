"""Compare document identities, preserving failed and undecided cases."""
import json
from collections import Counter

from experiments.resume_order import CASES, OLD, ROOT, api_case, base, prepare
from experiments.score_baseline import parse


def compare(first, second):
    if not first or not second:
        return "failed"
    if "판단불가" in (first, second):
        return "undecided"
    return "changed" if first == second else "same"


def condition(pred, group, line):
    if not pred:
        return "failed"
    rows = [r for r in pred[group] if r["line"] == line]
    if len(rows) != 1:
        return "missing" if not rows else "duplicate"
    return rows[0]["level"]


def load(folder, model, key, prompt):
    record = base.read(folder / model.replace(":", "_") / (key + ".json"))
    if (record["model"], record["id"], record["prompt_hash"]) != (model, key, base.digest(prompt)):
        raise ValueError(f"Unexpected record {model} {key}")
    return parse(record)[1]


def evaluate():
    original, prompts = base.prepare(), prepare()
    _, api_line = api_case()
    results = {}
    for model in base.MODELS:
        pairs, controls = {}, {}
        for key, prompt in prompts.items():
            new = load(ROOT, model, key, prompt)
            if key in original:
                old = load(OLD, model, key, original[key])
                a, b = old.get("resume"), new.get("resume")
                pairs[key] = [a, b, compare(a, b), old.get("decision"), new.get("decision")]
            else:
                level = condition(new, "required", 4) if key in CASES else condition(new, "preferred", api_line)
                controls[key] = [level, new.get("decision")]
        results[model] = dict(pairs=pairs, controls=controls)
        print(model, dict(Counter(r[2] for r in pairs.values())),
              sum(bool(a and b and a != b) for _, _, _, a, b in pairs.values()),
              [v for v in controls.values()])
    (ROOT / "comparison.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    evaluate()
