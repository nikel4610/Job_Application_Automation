"""Replay stage comparisons without model calls. Run with python -m experiments.replay_context."""
import json
from collections import Counter
from tempfile import TemporaryDirectory
from unittest.mock import patch

from experiments.score_stages import source_numbers, stage_row
from experiments.stage_comparison import ROOT, app, base, run_case, shared_inputs


def replay(old, assisted, profiles, mapping, folder):
    tasks = old["evidence"]["conditions"]

    def saved(stage, payload, schema):
        if stage == "match":
            if payload["conditions"].keys() != tasks.keys():
                raise ValueError("Condition split changed")
            for key, current in payload["conditions"].items():
                for field, value in current.items():
                    if json.loads(json.dumps(value)) != tasks[key][field]:
                        raise ValueError(f"Changed match input {key} {field}")
            return {k: dict(ids=t["model_ids"], level=t["level"]) for k, t in tasks.items()}, {}
        if stage != "review" or any(
                row["ids"] != tasks[key]["ids"] for key, row in payload["conditions"].items()):
            raise ValueError("Changed review input")
        return old["raw_review"], {}

    with patch.object(app, "generate", saved):
        path = run_case(old["source"], old["raw_extraction"], profiles, mapping, folder, assisted)
    return base.read(path)


def evaluate(folder):
    jobs, _ = shared_inputs()
    profiles = base.read(base.DATA / "profiles/resumes.json")
    mapping = base.read(base.DATA / "profiles/experience_map.json")
    manifest = base.read(ROOT / "manifest.json")
    for name, value in [("inputs", jobs), ("profiles", profiles), ("mapping", mapping)]:
        if base.digest(value) != manifest[name]:
            raise ValueError(name)
    rubric = base.read(base.DATA / "experiments/single_pass_rubric.json")
    sources = source_numbers(profiles)
    prior = base.read(ROOT / "scores.json")
    results = {}
    for mode in ("plain", "assisted"):
        rows = results[mode] = {}
        for key, (job, extraction) in jobs.items():
            path, = (ROOT / mode / key).glob("*.json")
            old = base.read(path)
            if old["source"] != job or old["raw_extraction"] != extraction or old["prompts"] != app.PROMPTS:
                raise ValueError(key)
            new = replay(old, mode == "assisted", profiles, mapping, folder)
            _, line, accepted = rubric["items"][key]
            before = stage_row(old, job, line, accepted, sources, True)
            if any(prior[key][mode + "_final"][k] != v for k, v in before.items()):
                raise ValueError("Previous scores changed")
            after = stage_row(new, job, line, accepted, sources, True)
            changes = {}
            for k, task in new["evidence"]["conditions"].items():
                was = old["evidence"]["conditions"][k]
                if task["final"] != was["final"]:
                    changes[k] = [was["final"], task["final"], task["review_reasons"]]
            rows[key] = dict(before=before, after=after, changes=changes)
            if changes or before["decision"] != after["decision"]:
                print(mode, key, changes, before["decision"], after["decision"])
        for phase in ("before", "after"):
            print(mode, phase, Counter(r[phase]["probe"] for r in rows.values()))
    (ROOT / "context_replay.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        evaluate(base.Path(temp))
