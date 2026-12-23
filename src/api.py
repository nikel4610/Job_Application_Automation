"""Local posting analysis for the n8n workflow."""

import json
from http.client import HTTPException as HTTPError

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from src import analyze_posting as engine, job_store
from src.collection.sources import normalize
from src.daily import router

app = FastAPI()
app.include_router(router)


class Posting(BaseModel):
    url: str
    text: str = ""
    company: str | None = None
    role: str | None = None
    collected_at: str | None = None


def ensure_open(item):
    reason = job_store.blocked(item, job_store.now())
    if reason:
        raise HTTPException(409, "closed" if reason == "마감" else "applied")


@app.post("/analyze")
def analyze(posting: Posting):
    try:
        job = normalize(posting.model_dump(exclude_none=True))
    except ValueError as exc:
        empty = str(exc) in ("missing_text", "missing_body") or (
            str(exc) == "missing_company_or_role" and len(posting.text.strip().splitlines()) == 2
        )
        raise HTTPException(422, "empty_body" if empty else "invalid_posting") from exc

    site, number = key = job["platform"], job["id"]
    if engine.reserved(number):
        raise HTTPException(409, "reserved")
    with job_store.database(engine.DATA) as db:
        previous = job_store.current(db, key)
        if previous:
            ensure_open(previous)
        try:
            status = job_store.save_job(db, job)
        except ValueError as exc:
            raise HTTPException(422, "invalid_posting") from exc
        if status == "stale":
            raise HTTPException(409, "stale")
        item = job_store.current(db, key)
        # Duplicate text keeps its original collection timestamp in the revision.
        job = json.loads(item["source"])
    ensure_open(item)

    issue = engine.source_issue(job["text"].splitlines(), engine.role_parts(job))
    if issue:
        raise HTTPException(422, issue)
    try:
        profiles, mapping, info = engine.load_profile("extended")
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(503, "profile_error") from exc
    folder = engine.DATA / "results" / site / number
    try:
        path = engine.analyze(job, profiles, folder, mapping, profile_info=info)
    except TimeoutError as exc:
        raise HTTPException(504, getattr(exc, "stage", "model") + "_timeout") from exc
    except (ConnectionError, HTTPError, RuntimeError, ValueError, KeyError, IndexError) as exc:
        stage = getattr(exc, "stage", None)
        reason = "model_error"
        if stage:
            cause = {"No assessable conditions": "empty", "Invalid source reference": "reference",
                     "Incomplete or unexpected model response": "incomplete"}.get(str(exc), type(exc).__name__)
            reason = f"{stage}:{cause}"
        raise HTTPException(502, reason) from exc

    # A user may have applied or refreshed the posting while Ollama was running.
    with job_store.database(engine.DATA) as db:
        latest = job_store.current(db, key)
        ensure_open(latest)
        if latest["version"] != item["version"]:
            raise HTTPException(409, "stale")
    report = json.loads(path.read_text(encoding="utf-8"))
    return {
        "platform": site,
        "id": number,
        "version": item["version"],
        "prediction": report["prediction"],
        "evidence": report["evidence"],
    }
