"""Single-worker daily queue. n8n receives counters only, never resume excerpts."""

import http.client
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException

from src import analyze_posting as engine, job_store
from src.collection.site_search import discover, fetch_details
from src.daily_report import snapshot, write_report

router = APIRouter()
lock = threading.Lock()
current_stage = None


def save(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def collect(root, day):
    config = json.loads((root / "search_config.json").read_text(encoding="utf-8-sig"))
    report = discover(config, ["saramin"], 0, root)
    save(root / "daily" / (day + "-search.json"), report)
    if not report["searches"] or any(s["status"] == "error" for s in report["searches"]):
        raise HTTPException(503, "search_failed")
    queue = []
    # Recover outstanding work that dropped out of today's top listings.
    for previous in sorted((root / "daily").glob("????-??-??.json"), reverse=True):
        old = json.loads(previous.read_text(encoding="utf8"))
        if "completed" in old:
            break
        queue.extend(r for r in old["queue"] if r["status"] == "pending")
        break
    seen = {row["id"] for row in queue}
    with job_store.database(root) as db:
        for row in report["items"]:
            if row["id"] in seen or engine.reserved(row["id"]):
                continue
            item = job_store.current(db, ("saramin", row["id"]))
            seen.add(row["id"])
            if item and (job_store.blocked(item, job_store.now()) or analyzed(db, item)):
                continue
            if item or row["status"] == "needs_body":
                queue.append({"id": row["id"], "career": row["career"], "status": "pending"})
        # Recheck open recommendations once per day, even if no longer in the top results.
        pending_ids = {row["id"] for row in queue}
        for job in job_store.listing(db, recommendations=True):
            number = job["id"]
            if job["platform"] == "saramin" and number not in pending_ids and not engine.reserved(number):
                queue.append({"id": number, "career": "", "status": "pending", "refresh": True})
    return {"started": job_store.now(), "queue": queue}


def analyzed(db, item):
    row = db.execute(
        """SELECT prediction FROM reports WHERE site=? AND number=? AND version=? AND profile='extended'
           ORDER BY filename DESC LIMIT 1""",
        (item["site"], item["number"], item["version"]),
    ).fetchone()
    if not row:
        return 0
    lines = json.loads(item["source"])["text"].splitlines()
    if engine.needs_split(lines):
        # A legacy report may combine unrelated positions. Never reuse it as a per-role report.
        return len(json.loads(row["prediction"]).get("roles", []))
    return 1


def prepare(root, row):
    """Fetch outside the transaction. Only the main thread writes the daily file."""
    if engine.reserved(row["id"]):
        row["status"] = "excluded"
        return
    key = ("saramin", row["id"])
    with job_store.database(root) as db:
        item = job_store.current(db, key)
        if item and job_store.blocked(item, job_store.now()):
            row["status"] = "excluded"
            return
    verify_employment = row["career"].endswith("정규직 외") and not row.get("regular_evidence")
    if item and not row.get("refresh") and not verify_employment:
        return
    detail = dict(row, platform="saramin", status="needs_body")
    fetch_details([detail], 1, root)
    for field in ("source", "regular_evidence"):
        if field in detail:
            row[field] = detail[field]
    if detail["status"] == "detail_error" and detail.get("reason", "").startswith(("HTTP Error 403", "HTTP Error 429")):
        raise HTTPException(503, "detail_access_limited")
    if detail["status"] in ("detail_error", "closed", "excluded", "review_employment"):
        row.update(status=detail["status"], reason=detail.get("reason", "")[:120])
    elif row.pop("refresh", False) and detail["status"] in ("duplicate", "stale"):
        row["status"] = "unchanged"


def process(root, row, following=None):
    global current_stage
    if lock.locked():
        current_stage = "detail"
    prepare(root, row)
    if row["status"] != "pending":
        return
    key = ("saramin", row["id"])
    with job_store.database(root) as db:
        item = job_store.current(db, key)
        if not item or job_store.blocked(item, job_store.now()):
            row["status"] = "excluded"
            return
        row["version"] = item["version"]
        source = json.loads(item["source"])
        parts = engine.role_parts(source)
        issue = engine.source_issue(source["text"].splitlines(), parts)
        if issue:
            row.update(status="review_roles" if issue == "review_roles" else "detail_error", reason=issue)
            return
        cached = analyzed(db, item)
        if cached:
            row.update(status="done", role_count=cached)
            return
    # One network worker, one model call. Wait for both before committing queue state.
    with ThreadPoolExecutor(max_workers=1) as pool:
        upcoming = pool.submit(prepare, root, following) if following else None
        if lock.locked():
            current_stage = "analysis"
        analyze_one(row, source)
        if row["status"] == "done":
            row["role_count"] = len(parts) or 1
        if upcoming:
            upcoming.result()


def analyze_one(row, source):
    from src.api import Posting, analyze

    try:
        analyze(Posting(**source))
        row["status"] = "done"
        row.pop("reason", None)
    except HTTPException as exc:
        if exc.status_code == 409:
            row["status"] = "excluded"
        elif exc.status_code in (502, 504):
            row["attempts"] = row.get("attempts", 0) + 1
            retry = (exc.status_code == 504 or exc.detail == "model_error"
                     or str(exc.detail).endswith(("ConnectionError", "RemoteDisconnected", "ConnectionResetError",
                                                  "ConnectionRefusedError", "IncompleteRead")))
            row["status"] = "pending" if retry and row["attempts"] < 2 else "failed"
            row["reason"] = exc.detail
        else:
            raise


def notify(path, count, failures):
    script = Path(__file__).with_name("notify.ps1")
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-File", str(script),
         str(path), str(count), str(failures)],
        check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
    )


@router.get("/daily/progress")
def progress():
    return snapshot(engine.DATA, datetime.now(job_store.KST).date().isoformat(), current_stage)


def finish(root, day, state):
    path, recommended, issues = write_report(root, day, state)
    notify(path, recommended, issues)
    state.update(completed=job_store.now(), recommendations=recommended, issues=issues)


def check_model():
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=5)
    try:
        conn.request("GET", "/api/tags")
        models = json.load(conn.getresponse())["models"]
        if not any(m["name"] == engine.MODEL for m in models):
            raise HTTPException(503, "model_missing")
    except (OSError, ValueError, KeyError, http.client.HTTPException) as exc:
        raise HTTPException(503, "model_unavailable") from exc
    finally:
        conn.close()


def step(action, now):
    if now.hour < 10:
        return {"next": "stop", "reason": "early"}
    root = engine.DATA
    day = now.date().isoformat()
    path = root / "daily" / (day + ".json")
    path.parent.mkdir(exist_ok=True)
    if path.exists():
        state = json.loads(path.read_text(encoding="utf8"))
    elif action == "collect":
        state = collect(root, day)
        save(path, state)
    else:
        return {"next": "stop", "reason": "not_started"}
    if "completed" in state:
        return {"next": "stop", "reason": "completed"}
    queue = state["queue"]
    pending = next((r for r in queue if r["status"] == "pending"), None)
    if pending and action == "next":
        for attempt in range(5):
            try:
                check_model()
                break
            except HTTPException as exc:
                if exc.detail != "model_unavailable" or attempt == 4:
                    raise
                if attempt == 0 and isinstance(exc.__cause__, ConnectionRefusedError):
                    exe = Path(os.environ["LOCALAPPDATA"]) / "Programs/Ollama/ollama.exe"
                    try:
                        subprocess.Popen(
                            [str(exe), "serve"], creationflags=subprocess.CREATE_NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"},
                        )
                    except OSError:
                        # Keep retrying in case the desktop app starts independently.
                        pass
                time.sleep(15)
        following = next((r for r in queue if r is not pending and r["status"] == "pending"), None)
        try:
            process(root, pending, following)
        finally:
            save(path, state)
    elif not pending and action == "finish":
        finish(root, day, state)
        save(path, state)
        return {"next": "stop", "recommendations": state["recommendations"], "issues": state["issues"]}
    left = sum(r["status"] == "pending" for r in queue)
    return {"next": "next" if left else "finish", "remaining": left}


@router.post("/daily/{action}")
def daily(action: str, x_workflow: str = Header()):
    global current_stage
    if action not in ("collect", "next", "finish") or x_workflow != "daily":
        raise HTTPException(400, "invalid_action")
    if not lock.acquire(blocking=False):
        return {"next": "stop", "reason": "busy"}
    try:
        current_stage = {"collect": "search", "next": "checking", "finish": "finishing"}[action]
        return step(action, datetime.now(job_store.KST))
    finally:
        current_stage = None
        lock.release()


if __name__ == "__main__":
    print(json.dumps(progress(), ensure_ascii=False, indent=2))
