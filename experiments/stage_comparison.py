"""Paired validation experiment. Run from repo root with python -m experiments.stage_comparison."""

import json
from unittest.mock import patch

from src import analyze_posting as app
from experiments import baseline_a as base

ROOT = base.DATA / "experiments/stage_comparison"


def shared_inputs():
    prompts = base.prepare()
    manifest = base.read(base.DATA / "experiments/single_pass/manifest.json")
    if manifest["prompt_hashes"] != {k: base.digest(v) for k, v in prompts.items()}:
        raise ValueError("Baseline inputs changed")
    jobs = {}
    for key in prompts:
        saved = base.read(base.DATA / "rechecks/20261216-review" / (key + ".json"))
        job = base.read(base.DATA / "postings" / (key + ".json"))
        if (
            saved["source"]["text"] != job["text"]
            or saved["model"] != app.MODEL
            or saved["prompts"] != app.PROMPTS
        ):
            raise ValueError(key)
        jobs[key] = job, saved["raw_extraction"]
    return jobs, manifest


def run_case(job, extraction, profiles, mapping, folder, assisted):
    generate = app.generate

    def call(stage, payload, schema):
        if stage == "extract":
            return extraction, {}
        if stage == "match" and not assisted:
            for task in payload["conditions"].values():
                task["candidates"] = {}
        return generate(stage, payload, schema)

    def original_refs(task, refs, entries):
        return list(dict.fromkeys(refs))

    with (
        patch.object(app, "generate", call),
        patch.object(app, "grounded_refs", app.grounded_refs if assisted else original_refs),
    ):
        return app.analyze(job, profiles, folder, mapping)


def main():
    jobs, previous = shared_inputs()
    tags = {t["name"]: t["digest"] for t in base.info("tags")["models"]}
    if tags[app.MODEL] != previous["models"][app.MODEL]:
        raise ValueError("Model or version changed")
    profiles = base.read(base.DATA / "profiles/resumes.json")
    mapping = base.read(base.DATA / "profiles/experience_map.json")
    ROOT.mkdir(parents=True, exist_ok=True)
    # Include all split-out policy and prompt modules when checking experiment compatibility.
    files = [
        base.Path(__file__),
        base.Path(app.__file__),
        *sorted(base.Path(app.policy.__file__).parent.glob("*.py")),
    ]
    settings = dict(
        version=base.info("version"),
        model=tags[app.MODEL],
        inputs=base.digest(jobs),
        mapping=base.digest(mapping),
        profiles=base.digest(profiles),
        prompts=app.PROMPTS,
        code=[base.digest(p.read_text(encoding="utf8")) for p in files],
    )
    path = ROOT / "manifest.json"
    if path.exists() and base.read(path) != settings:
        raise ValueError("Experiment changed")
    if not path.exists():
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf8")
    base.run(ROOT / "single", [app.MODEL])
    for key, (job, extraction) in jobs.items():
        for mode in ("plain", "assisted"):
            folder = ROOT / mode / key
            if any(folder.glob("*.json")):
                continue
            print(key, mode, flush=True)
            report = run_case(job, extraction, profiles, mapping, folder, mode == "assisted")
            print(base.read(report)["elapsed_seconds"], flush=True)


if __name__ == "__main__":
    main()
