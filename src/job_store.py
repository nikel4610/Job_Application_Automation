"""Local job revisions, recommendation history and user-managed application stages."""

import argparse
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
KST = timezone(timedelta(hours=9))
STAGES = ("미검토", "검토 중", "지원 예정", "지원 완료", "서류 합격", "면접", "최종 결과")
SITES = ("saramin", "wanted", "jobkorea")


def now():
    return datetime.now(KST).isoformat()


@contextmanager
def database(data=DATA):
    data.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(data / "jobs.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS jobs (
                site TEXT, number TEXT, version INTEGER NOT NULL DEFAULT 0,
                last_seen TEXT NOT NULL, closed_at TEXT, stage TEXT NOT NULL DEFAULT '미검토',
                PRIMARY KEY(site, number)
            );
            CREATE TABLE IF NOT EXISTS revisions (
                site TEXT, number TEXT, version INTEGER, source TEXT NOT NULL, deadline TEXT,
                PRIMARY KEY(site, number, version),
                FOREIGN KEY(site, number) REFERENCES jobs
            );
            CREATE TABLE IF NOT EXISTS reports (
                site TEXT, number TEXT, version INTEGER, filename TEXT, model TEXT, profile TEXT,
                prediction TEXT NOT NULL, PRIMARY KEY(site, number, filename),
                FOREIGN KEY(site, number, version) REFERENCES revisions
            );
            CREATE TABLE IF NOT EXISTS events (
                site TEXT, number TEXT, at TEXT NOT NULL, event TEXT NOT NULL,
                FOREIGN KEY(site, number) REFERENCES jobs
            );
        """)
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def deadline(text):
    # Only explicit, fully dated cutoffs. A failed request never implies closure.
    matches = re.findall(
        r"^마감일\s*:?\s*(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})\s+(\d{1,2}):(\d{2})\s*$", text, re.M
    )
    if len(set(matches)) != 1:
        return None
    year, month, day, hour, minute = map(int, matches[0])
    if (hour, minute) == (24, 0):
        return (datetime(year, month, day, tzinfo=KST) + timedelta(days=1)).isoformat()
    return datetime(year, month, day, hour, minute, tzinfo=KST).isoformat()


def current(db, key):
    return db.execute(
        """SELECT j.*, r.source, r.deadline FROM jobs j JOIN revisions r
                         USING(site, number, version) WHERE site=? AND number=?""",
        key,
    ).fetchone()


def recommendation_text(job):
    lines = job["text"].splitlines()
    company = job.get("company")
    if company and len(lines) > 1 and lines[0] == company and lines[1] == job.get("role"):
        lines[1] = lines[1].removeprefix(company + " ")
    return [line.replace("접수양식 사람인 이력서 양식 제출서류", "접수양식 제출서류")
            if line.startswith("지원방법 ") else line for line in lines]


def save_job(db, job):
    key = job["platform"], job["id"]
    if key[0] not in SITES or not re.fullmatch("[1-9][0-9]*", key[1]) or not job["text"].strip():
        raise ValueError("invalid posting")
    stamp = datetime.fromisoformat(job["collected_at"])
    if stamp.tzinfo is None:
        raise ValueError("timezone required")
    stamp = stamp.astimezone(KST).isoformat()
    old = current(db, key)
    if old:
        previous = json.loads(old["source"])
        if previous["text"] == job["text"] or (
            key[0] == "saramin" and previous.get("images_to_review") == job.get("images_to_review")
            and recommendation_text(previous) == recommendation_text(job)
        ):
            db.execute(
                "UPDATE jobs SET last_seen=max(last_seen,?) WHERE site=? AND number=?", (stamp, *key)
            )
            return "duplicate"
        if stamp < old["last_seen"]:
            return "stale"
        if (
            stamp == old["last_seen"]
            and db.execute(
                """SELECT 1 FROM revisions WHERE site=? AND number=?
                   AND json_extract(source,'$.text')=? AND json_extract(source,'$.collected_at')=?""",
                (*key, job["text"], job["collected_at"]),
            ).fetchone()
        ):
            return "stale"
    else:
        db.execute("INSERT INTO jobs(site,number,last_seen) VALUES(?,?,?)", (*key, stamp))
    version = old["version"] + 1 if old else 1
    db.execute(
        "INSERT INTO revisions VALUES(?,?,?,?,?)",
        (*key, version, json.dumps(job, ensure_ascii=False), deadline(job["text"])),
    )
    db.execute("UPDATE jobs SET version=?,last_seen=? WHERE site=? AND number=?", (version, stamp, *key))
    return "changed" if old else "new"


def set_status(db, key, status):
    item = current(db, key)
    if not item:
        raise ValueError("등록되지 않은 공고")
    stamp = now()
    if status in ("마감", "접수 중"):
        if bool(item["closed_at"]) == (status == "마감"):
            return
        if status == "접수 중" and item["deadline"] and item["deadline"] <= stamp:
            raise ValueError("마감 시각이 지난 공고입니다. 갱신된 원문을 먼저 등록하세요.")
        db.execute(
            "UPDATE jobs SET closed_at=? WHERE site=? AND number=?",
            (stamp if status == "마감" else None, *key),
        )
    elif status in STAGES:
        if status == item["stage"]:
            return
        db.execute("UPDATE jobs SET stage=? WHERE site=? AND number=?", (status, *key))
    else:
        raise ValueError("지원 상태 확인 필요")
    db.execute("INSERT INTO events VALUES(?,?,?,?)", (*key, stamp, status))


def blocked(item, at):
    if item["stage"] in STAGES[3:]:
        return "지원 완료 이후"
    if item["closed_at"] or (item["deadline"] and item["deadline"] <= at):
        return "마감"
    return None


def save_report(db, path):
    report = json.loads(path.read_text(encoding="utf-8-sig"))
    job = report["source"]
    key = job["platform"], job["id"]
    if key != (path.parent.parent.name, path.parent.name):
        raise ValueError("report identity mismatch")
    # An older analysis must not replace the recommendation for a revised posting.
    row = db.execute(
        """SELECT version FROM revisions WHERE site=? AND number=?
        AND json_extract(source,'$.text')=? AND json_extract(source,'$.collected_at')=?
        ORDER BY version DESC LIMIT 1""",
        (*key, job["text"], job["collected_at"]),
    ).fetchone()
    if not row:
        raise ValueError("등록된 공고 원문과 분석 결과가 일치하지 않습니다.")
    db.execute(
        """INSERT INTO reports VALUES(?,?,?,?,?,?,?)
                  ON CONFLICT(site,number,filename) DO NOTHING""",
        (
            *key,
            row[0],
            path.name,
            report["model"],
            report["profile"]["kind"],
            json.dumps(report["prediction"], ensure_ascii=False),
        ),
    )


def sync(db, data):
    for path in sorted((data / "collected").glob("*/*.json")):
        job = json.loads(path.read_text(encoding="utf-8-sig"))
        if (job["platform"], job["id"]) != (path.parent.name, path.stem):
            raise ValueError("posting identity mismatch")
        save_job(db, job)
    for site in SITES:
        for path in sorted((data / "results" / site).glob("*/*.json")):
            if not db.execute(
                "SELECT 1 FROM reports WHERE site=? AND number=? AND filename=?",
                (site, path.parent.name, path.name),
            ).fetchone():
                save_report(db, path)


def recommended_roles(prediction):
    return [r for r in prediction.get("roles", []) if r["decision"] in ("지원", "검토 후 지원")]


def listing(db, recommendations=False, at=None):
    at = at or now()
    for item in db.execute("""SELECT j.*, r.source, r.deadline, p.prediction
            FROM jobs j JOIN revisions r USING(site,number,version)
            LEFT JOIN reports p ON p.rowid=(SELECT rowid FROM reports
                WHERE site=j.site AND number=j.number AND version=j.version AND profile='extended'
                ORDER BY filename DESC LIMIT 1) ORDER BY last_seen DESC, site, number"""):
        job = json.loads(item["source"])
        prediction = json.loads(item["prediction"] or "{}")
        if recommendations and (
            blocked(item, at) or prediction.get("decision") not in ("지원", "검토 후 지원")
        ):
            continue
        selected = recommended_roles(prediction)
        closed = item["closed_at"] or (item["deadline"] and item["deadline"] <= at)
        yield dict(
            platform=item["site"],
            id=item["number"],
            company=job["company"],
            role=" / ".join(r["role"] for r in selected) if selected else job["role"],
            recommended_roles=[{k: r[k] for k in ("role", "decision", "recommendation")} for r in selected],
            status="마감" if closed else ("수정" if item["version"] > 1 else "신규"),
            version=item["version"],
            deadline=item["deadline"],
            stage=item["stage"],
            decision=prediction.get("decision"),
            resume=prediction.get("recommendation"),
            url=job["url"],
        )


def history(db, key):
    if not current(db, key):
        raise ValueError("등록되지 않은 공고")
    result = {}
    for name in ("revisions", "reports", "events"):
        rows = db.execute(f"SELECT * FROM {name} WHERE site=? AND number=? ORDER BY rowid", key)
        result[name] = [dict(row) for row in rows]
        for row in result[name]:
            for field in ("source", "prediction"):
                if field in row:
                    row[field] = json.loads(row[field])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("sync", "list", "recommend", "history", "set"):
        command = commands.add_parser(name)
        if name in ("history", "set"):
            command.add_argument("platform", choices=SITES)
            command.add_argument("number")
        if name == "set":
            command.add_argument("status", choices=(*STAGES, "마감", "접수 중"))
    args = parser.parse_args(argv)
    try:
        with database(DATA) as db:
            if args.action == "sync":
                sync(db, DATA)
            if args.action in ("history", "set"):
                key = args.platform, args.number
                if args.action == "set":
                    set_status(db, key, args.status)
                    result = [r for r in listing(db) if (r["platform"], r["id"]) == key]
                else:
                    result = history(db, key)
            else:
                result = list(listing(db, args.action == "recommend"))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
