"""Preserve the first input and persist later revisions in the job store."""

import json

from .. import job_store
from .sources import ClosedPosting, normalize, saramin_html, signature


def record_closure(root, number):
    with job_store.database(root.parent) as db:
        key = ("saramin", number)
        if job_store.current(db, key):
            job_store.set_status(db, key, "마감")


def store(row, root):
    dest = root / row["platform"] / (row["id"] + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with job_store.database(root.parent) as db:
        if dest.exists():
            old = json.loads(dest.read_text(encoding="utf8"))
            key = row["platform"], row["id"]
            if not job_store.current(db, key):
                job_store.save_job(db, old)
            return job_store.save_job(db, row), []
        status = job_store.save_job(db, row)
        with dest.open("x", encoding="utf8") as stream:
            json.dump(row, stream, ensure_ascii=False, indent=2)
    candidates = []
    for file in sorted(root.glob("*/*.json")):
        if file == dest:
            continue
        old = json.loads(file.read_text(encoding="utf8"))
        if signature(old) == signature(row):
            candidates.append(old["platform"] + "/" + old["id"])
    return status, candidates


def collect(paths, root):
    for path in paths:
        try:
            if path.suffix.lower() in (".html", ".htm"):
                row = saramin_html(path)
            else:
                row = normalize(json.loads(path.read_text(encoding="utf-8-sig")))
            status, matches = store(row, root)
            yield dict(
                file=path.name,
                status=status,
                platform=row["platform"],
                id=row["id"],
                possible_reposts=matches,
                images_to_review=row.get("images_to_review", 0),
            )
        except ClosedPosting as exc:
            record_closure(root, exc.number)
            yield dict(file=path.name, status="closed", platform="saramin", id=exc.number)
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            yield dict(
                file=path.name,
                status="error",
                reason=str(exc) if type(exc) is ValueError else type(exc).__name__,
            )
