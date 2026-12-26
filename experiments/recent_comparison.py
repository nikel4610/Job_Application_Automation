"""Isolated benchmark for full postings. No production writes or holdout loads."""
import hashlib
import time
from pathlib import Path

from experiments import measure_comparison as meter
from experiments import production_comparison as cmp

ROOT = cmp.base.DATA / "experiments" / "recent60"
read = cmp.base.read
digest = cmp.base.digest


def inputs():
    spec = read(ROOT / "manifest.json")
    gold = read(ROOT / "gold.json")
    if digest(gold) != spec["labels"] or set(spec["order"]) != set(gold) or len(gold) != 60:
        raise ValueError("Label or split mismatch")
    split = read(cmp.base.DATA / "evaluation_split.json")
    reserved = set(map(str, split["development"])) | {
        str(item["id"]) for group in ("validation", "holdout") for item in split[group]}
    if reserved.intersection(gold) or len(spec["order"]) != 60:
        raise ValueError("Overlapping benchmark")
    jobs = {}
    for k in spec["order"]:
        if not k.isdigit() or cmp.app.reserved(k):
            raise ValueError("Invalid id")
        job = read(ROOT / "inputs" / (k + ".json"))
        if digest(job) != spec["inputs"][k] or job["id"] != k or {"manual", "reference"} & job.keys():
            raise ValueError("Posting changed")
        jobs[k] = job
    bundle = cmp.app.load_profile("extended")
    if digest(bundle) != spec["profile"] or digest(cmp.app.PROMPTS) != spec["prompts"]:
        raise ValueError("Profile or prompts changed")
    for file, sha in spec["code"].items():
        if hashlib.sha256((cmp.base.DATA.parent / file).read_bytes()).hexdigest() != sha:
            raise ValueError("Code changed: " + file)
    return jobs, gold, bundle


def run():
    jobs, gold, bundle = inputs()
    tags = {m["name"]: m["digest"] for m in cmp.base.info("tags")["models"]}
    lock = dict(labels=digest(gold), manifest=digest(read(ROOT / "manifest.json")),
                version=cmp.base.info("version"), models={m: tags[m] for m in cmp.base.MODELS})
    if not (ROOT / "lock.json").exists():
        cmp.save(ROOT / "lock.json", lock)
    if read(ROOT / "lock.json") != lock:
        raise ValueError("Runtime or benchmark changed")
    meter.sample = meter.sampler()
    meter.original = cmp.run_case
    for model in cmp.base.MODELS:
        for k, job in jobs.items():
            folder = ROOT / "results" / model.replace(":", "_") / k
            if (folder / "status.json").exists():
                continue
            if cmp.base.info("ps")["models"]:
                raise RuntimeError("Ollama is busy")
            if (folder / "measurements.json").exists():
                raise RuntimeError("Unfinished result requires review: " + k)
            start = time.perf_counter()
            try:
                path = meter.measure(model, job, *bundle, folder)
                result = dict(report=path.name)
            except (ValueError, RuntimeError, IndexError, TypeError, KeyError, OSError, AttributeError) as exc:
                result = dict(error=type(exc).__name__, stage=getattr(exc, "stage", "unknown"))
            finally:
                elapsed = time.perf_counter() - start
                cmp.unload(model)
            cmp.save(folder / "status.json", dict(**result, seconds=elapsed, unloaded=True))


if __name__ == "__main__":
    run()
