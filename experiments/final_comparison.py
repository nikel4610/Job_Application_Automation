"""One frozen, single-model holdout. Run as a separate process."""
import json
import sqlite3
from unittest.mock import patch

from experiments import recent_comparison as recent
from experiments import score_recent as score

cmp = recent.cmp
read = recent.read
digest = recent.digest
ROOT = recent.ROOT.parent / "final_v1"
MODEL = "gemma4:12b"


def validate(order, reserved, excluded, gold):
    if len(order) != 20 or set(order) != set(gold) or len(gold) != 20:
        raise ValueError("Expected 20 distinct labeled postings")
    for key in order:
        if not key.isascii() or not key.isdigit() or key not in reserved or key in excluded:
            raise ValueError("Unreserved or overlapping posting")
        if not gold[key] or len({r["role"] for r in gold[key]}) != len(gold[key]):
            raise ValueError("Missing or duplicate role")
        for label in gold[key]:
            if (not label["reason"] or label["decision"] not in {"지원", "검토 후 지원", "보류", "비추천"}
                    or label["resume"] not in {"data_engineer", "automation", "확인 필요"}
                    or not label["duties"] or not isinstance(label["required"], list)
                    or not isinstance(label["preferred"], list)):
                raise ValueError("Incomplete role label")
            score.sc.source_rows(label)


def prepare():
    previous, _, bundle = recent.inputs()
    split = read(cmp.base.DATA / "evaluation_split.json")
    reserved = {str(i["id"]) for i in split["holdout"]}
    excluded = set(previous) | set(map(str, split["development"])) | {str(i["id"]) for i in split["validation"]}
    with sqlite3.connect((cmp.base.DATA / "jobs.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        excluded.update(row[0] for row in db.execute("SELECT number FROM jobs"))
    gold = read(ROOT / "gold.json")
    selection = read(ROOT / "selection.json")
    order = [r["id"] for r in selection]
    validate(order, reserved, excluded, gold)
    jobs = {}
    for key in order:
        job = read(ROOT / "inputs" / (key + ".json"))
        if (job["id"] != key or job["url"] != "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=" + key
                or set(job) - {"platform", "id", "url", "company", "role", "collected_at", "text", "images_to_review"}
                or not cmp.app.reserved(key)):
            raise ValueError("Invalid input")
        for label in gold[key]:
            for n, item in score.sc.source_rows(label)[0].items():
                if n < 1 or job["text"].splitlines()[n-1] != item["part"]:
                    raise ValueError("Source line differs")
        jobs[key] = job
    lock = read(recent.ROOT / "lock.json")
    if lock["manifest"] != digest(read(recent.ROOT / "manifest.json")):
        raise ValueError("Comparison changed")
    spec = dict(selection=selection, labels=digest(gold), comparison=lock["manifest"],
                inputs={k: digest(v) for k, v in jobs.items()}, model=MODEL,
                model_digest=lock["models"][MODEL], version=lock["version"])
    path = ROOT / "manifest.json"
    if not path.exists():
        if (ROOT / "results").exists():
            raise ValueError("Results predate manifest")
        cmp.save(path, spec)
    if read(path) != spec:
        raise ValueError("Frozen evaluation changed")
    return jobs, gold, bundle, spec


def main():
    jobs, gold, bundle, spec = prepare()
    tags = {m["name"]: m["digest"] for m in cmp.base.info("tags")["models"]}
    if tags.get(MODEL) != spec["model_digest"] or cmp.base.info("version") != read(ROOT / "runtime.json")["version"]:
        raise ValueError("Runtime changed")
    # Reuse the original timing, retry and unload loop without changing production settings.
    with patch.object(recent, "ROOT", ROOT), patch.object(recent, "inputs", return_value=(jobs, gold, bundle)), \
            patch.object(cmp.base, "MODELS", (MODEL,)), patch.object(score, "ROOT", ROOT):
        recent.run()
        result = score.analyze(MODEL, jobs, gold)
    result.pop("subsets")
    path = ROOT / "scores.json"
    if not path.exists():
        cmp.save(path, result)
    if read(path) != json.loads(json.dumps(result)):
        raise ValueError("First score differs")
    print(result["final"]["recommendation"], result["performance"])


if __name__ == "__main__":
    main()
