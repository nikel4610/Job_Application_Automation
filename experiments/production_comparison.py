"""Run locally in a separate process. Only the validation split is eligible."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from experiments import baseline_a as base
from src import analyze_posting as app
from src.analysis import ollama

ROOT = base.DATA / "experiments" / "production_v1"
RUBRIC = Path(__file__).with_name("scoring.md")


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)


def split_ids(split):
    dev = split["development"]
    validation, final = ([str(x["id"]) for x in split[k]] for k in ("validation", "holdout"))
    ids = list(map(str, dev)) + validation + final
    if (len(dev), len(validation), len(final)) != (4, 12, 20) or len(set(ids)) != 36 or not all(
            i.isascii() and i.isdigit() for i in ids):
        raise ValueError("Invalid evaluation split")
    return validation


def prepare():
    split = base.read(base.DATA / "evaluation_split.json")
    profiles, mapping, info = app.load_profile("extended")
    jobs = {}
    for key in split_ids(split):
        if app.reserved(key):
            raise ValueError("Reserved posting")
        job = base.read(base.DATA / "postings" / (key + ".json"))
        if parse_qs(urlsplit(job["url"]).query).get("rec_idx") != [key]:
            raise ValueError("Unexpected source identity")
        jobs[key] = {k: job[k] for k in ("url", "text", "scope", "collected_at")}
    root = base.DATA.parent
    files = [*sorted((root / "src").rglob("*.py")), Path(__file__), RUBRIC, Path(base.__file__)]
    manifest = {
        "split": base.digest(split), "inputs": {k: base.digest(v) for k, v in jobs.items()},
        "profile": base.digest([profiles, mapping, info]), "prompts": base.digest(app.PROMPTS),
        "models": list(base.MODELS),
        "versions": {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
    }
    path = ROOT / "manifest.json"
    if path.exists() and manifest != base.read(path):
        raise ValueError("Production comparison inputs changed")
    if not path.exists():
        save(path, manifest)
    for key, job in jobs.items():
        path = ROOT / "inputs" / (key + ".json")
        if not path.exists():
            save(path, job)
        if base.read(path) != job:
            raise ValueError("Snapshot mismatch")
    return jobs, profiles, mapping, info


def run_case(model, job, profiles, mapping, info, folder):
    # Both the transport and the report import the model name.
    with patch.object(app, "MODEL", model), patch.object(ollama, "MODEL", model):
        return app.analyze(job, profiles, folder, mapping, profile_info=info)


def unload(model):
    base.info("generate", {"model": model, "keep_alive": 0, "stream": False})
    for _ in range(60):
        if not any(m["name"] == model for m in base.info("ps")["models"]):
            return
        time.sleep(0.5)
    raise RuntimeError("Model still loaded")


def run(models):
    jobs, profiles, mapping, info = prepare()
    gold = base.read(ROOT / "gold.json")
    if set(gold) != set(jobs) or not all(roles and all(
            role.get("decision") and role.get("resume") and role.get("reason") and role.get("role")
            and all(isinstance(role.get(k), list) for k in ("required", "preferred", "duties"))
            for role in roles) for roles in gold.values()):
        raise ValueError("Incomplete manual labels")
    tags = {m["name"]: m["digest"] for m in base.info("tags")["models"]}
    lock = {"labels": base.digest(gold), "models": {m: tags[m] for m in base.MODELS},
            "version": base.info("version"), "manifest": base.digest(base.read(ROOT / "manifest.json"))}
    path = ROOT / "lock.json"
    if not path.exists():
        save(path, lock)
    if base.read(path) != lock:
        raise ValueError("Labels, model or runtime changed")
    for model in models:
        if base.info("ps")["models"]:
            raise RuntimeError("Ollama is busy")
        for key, job in jobs.items():
            folder = ROOT / "results" / model.replace(":", "_") / key
            if (folder / "status.json").exists():
                continue
            start = time.perf_counter()
            try:
                report = run_case(model, job, profiles, mapping, info, folder)
                result = {"report": report.name}
            except (ValueError, RuntimeError, KeyError, IndexError, TimeoutError, OSError) as exc:
                result = {"error": type(exc).__name__, "stage": getattr(exc, "stage", "unknown")}
            finally:
                elapsed = time.perf_counter() - start
                unload(model)
            save(folder / "status.json", {**result, "seconds": elapsed, "unloaded": True})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", nargs="+", choices=base.MODELS)
    args = parser.parse_args()
    if args.run:
        run(args.run)
    else:
        jobs, profiles, _, _ = prepare()
        print(len(jobs), "validation inputs;", len(app.catalog(profiles)[0]), "evidence entries")
