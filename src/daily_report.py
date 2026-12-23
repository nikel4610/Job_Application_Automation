"""Read daily queue state and render the local report without running the collector."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime

from src import job_store

ISSUE_STATUSES = ("failed", "detail_error", "review_employment", "review_roles")


def role_count(queue):
    return sum(r.get("role_count", 1) for r in queue if r["status"] == "done")


def analyzed_targets(queue):
    return {(r["id"], r["version"]) for r in queue if r["status"] == "done"}


def recommendations(root, targets):
    if not targets:
        return []
    uri = (root / "jobs.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [j for j in job_store.listing(db, recommendations=True)
                if j["platform"] == "saramin" and (j["id"], j["version"]) in targets]


def snapshot(root, day, current_stage=None):
    path = root / "daily" / (day + ".json")
    if path.exists():
        state = json.loads(path.read_text(encoding="utf8"))
        updated = datetime.fromtimestamp(path.stat().st_mtime, job_store.KST).isoformat()
    else:
        state, updated = {}, None
    queue = state.get("queue", [])
    counts = Counter(r["status"] for r in queue)
    total = len(queue)
    processed = total - counts["pending"]
    if "completed" in state:
        stage = "completed"
    elif current_stage:
        stage = current_stage
    elif not state:
        stage = "not_started"
    else:
        stage = "waiting" if counts["pending"] else "finishing"
    recommended = state.get("recommendations")
    if recommended is None:
        recommended = len(recommendations(root, analyzed_targets(queue)))
    return dict(day=day, stage=stage, total=total, processed=processed, remaining=counts["pending"],
                percent=round(processed * 100 / total, 1) if total else (100 if "completed" in state else 0),
                updated=updated, recommendations=recommended, analyzed_roles=role_count(queue),
                issues=sum(counts[key] for key in ISSUE_STATUSES),
                **{key: counts[key] for key in ("done", *ISSUE_STATUSES, "unchanged", "closed", "excluded")})


def write_report(root, day, state):
    targets = analyzed_targets(state["queue"])
    issues = [r for r in state["queue"] if r["status"] in ISSUE_STATUSES]
    rows = recommendations(root, targets)
    path = root / "daily" / (day + ".txt")
    lines = [f"{day} 채용공고 추천", f"대상 {len(state['queue'])}건 · 분석 완료 {len(targets)}건 · 추천 {len(rows)}건 · 확인 필요 {len(issues)}건"]
    lines.append(f"분석 직무 {role_count(state['queue'])}개")
    for job in rows:
        if job.get("recommended_roles"):
            lines.extend(["", job["company"]])
            lines.extend(f"{r['role']} · {r['decision']} · {r['recommendation']}" for r in job["recommended_roles"])
        else:
            lines.extend(["", f"{job['company']} | {job['role']}", f"{job['decision']} · {job['resume']}"])
        lines.extend([f"마감 {job['deadline'] or '원문 확인'}", job["url"]])
    if issues:
        lines.append("\n직접 확인할 공고")
        for row in issues:
            lines.append(f"{row['status']} https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={row['id']}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return path, len(rows), len(issues)
