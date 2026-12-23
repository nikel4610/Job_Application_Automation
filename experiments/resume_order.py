"""Run with python -m experiments.resume_order from the repository root."""
from experiments.profile_controls import CASES, TASK
from experiments import baseline_a as base

ROOT = base.DATA / "experiments/resume_order"
OLD = base.DATA / "experiments/single_pass"


def api_case():
    candidates = []
    for key in base.read(base.DATA / "evaluation_split.json")["development"]:
        job = base.read(base.DATA / "postings" / f"{key}.json")
        for n, line in enumerate(job["text"].splitlines(), 1):
            if "외부 API" in line:
                candidates.append((job, n))
    if len(candidates) != 1:
        raise ValueError("Expected one external API condition in development cases")
    return candidates[0]


def prepare():
    original = base.prepare()
    previous = base.read(OLD / "manifest.json")
    if previous["prompt_hashes"] != {k: base.digest(v) for k, v in original.items()}:
        raise ValueError("Baseline inputs changed")
    profiles = base.read(base.DATA / "profiles/resumes.json")
    swapped = {"automation": profiles["data_engineer"], "data_engineer": profiles["automation"]}
    prompts = {i: base.inputs(swapped, base.read(base.DATA / "postings" / (i + ".json")))
               for i in original}
    job, _ = api_case()
    prompts["with-api"] = base.inputs(profiles, job)
    for profile in profiles.values():
        matches = [row for rows in profile.values() for row in rows if "API" in row["text"].upper()]
        if len(matches) != 1:
            raise ValueError("Check API evidence")
        matches[0]["text"] = "(빈 항목)"
    prompts["without-api"] = base.inputs(profiles, job)
    for label, (_, text, _) in CASES.items():
        prompts[label] = (base.INSTRUCTION.replace("1~48", "1~2") +
                          f"\n이력서 A\n1: {text}\n이력서 B\n2: {text}\n채용공고\n" +
                          "\n".join(f"{i}: {s}" for i, s in enumerate(TASK["text"].splitlines(), 1)))
    return prompts


if __name__ == "__main__":
    prompts = prepare()
    manifest = base.read(OLD / "manifest.json")
    tags = {m["name"]: m["digest"] for m in base.info("tags")["models"]}
    for key, value in dict(models={m: tags[m] for m in base.MODELS}, version=base.info("version"),
                           system=base.SYSTEM, options=base.OPTIONS, format=base.FORMAT).items():
        if manifest[key] != value:
            raise ValueError(f"Baseline changed: {key}")
    base.run_prompts(ROOT, base.MODELS, prompts)
