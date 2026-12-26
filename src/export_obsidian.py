"""Publish the daily search and resume decisions without changing the running collector."""
import argparse
import json
import logging
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from src import job_store
from src.daily_report import ISSUE_STATUSES, role_count

LABELS = {"automation": "AI 업무 자동화 및 시스템 운영", "data_engineer": "데이터 엔지니어"}
STATUS = {
    "review_roles": "직무 구분 확인", "pending": "분석 대기", "done": "분석 완료", "review_employment": "고용형태 확인",
    "failed": "분석 실패", "detail_error": "본문 확인 필요", "excluded": "제외",
    "unchanged": "변경 없음", "known": "기존 공고", "needs_body": "본문 미수집", "closed": "마감",
}
BEGIN = "<!-- job-report:start -->"
END = "<!-- job-report:end -->"


def clean(value):
    text = " ".join(str(value or "미표기").split())
    return re.sub(r"([\\|\[\]*_~<>#\x60])", r"\\\1", text)


def write_note(path, day, lines):
    body = BEGIN + "\n" + "\n".join(lines) + "\n" + END
    old = None
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if old.count(BEGIN) != 1 or old.count(END) != 1 or old.index(BEGIN) > old.index(END):
            raise ValueError(f"Unmanaged note: {path}")
        text = old.split(BEGIN)[0] + body + old.split(END)[1]
        if text != old:
            text = re.sub(r"(?m)^updated: [0-9-]+$", "updated: " + job_store.now()[:10], text, count=1)
        if old == text:
            return
    else:
        text = (f"---\ntype: reference\ncreated: {day}\nupdated: {day}\n---\n\n" + body
                + "\n\n## 개인 메모\n\n")
    tmp = path.with_suffix(".job-export.tmp")
    tmp.write_text(text, encoding="utf-8")
    if (path.read_text(encoding="utf-8") if path.exists() else None) != old:
        raise RuntimeError("Note changed during sync")
    tmp.replace(path)


def snapshot(root, day, results, state, db):
    queue = {r["id"]: r for r in state.get("queue", [])}
    items = {r["id"]: r for r in results["items"]}
    for number in queue:
        items.setdefault(number, {})
    failed = any(s["status"] == "error" for s in results["searches"])
    phase = "검색 오류" if failed else ("완료" if state.get("completed") else "처리 중")
    counts = Counter(r["status"] for r in queue.values())
    shared = [f"**{phase}** · 검색 {len(results['items'])}건 · 처리 대상 {len(queue)}건 · 분석 완료 {counts['done']}건 · 분석 직무 {role_count(queue.values())}개 · 대기 {counts['pending']}건",
              "", "> 자동 갱신 영역입니다. 직접 쓴 내용은 아래 개인 메모에 남겨 주세요.", ""]
    table = ["| 회사 · 공고 | 직무 | 지역 | 경력 | 마감 | 처리 상태 | 본문 |",
             "|---|---|---|---|---|---|---|"]
    summaries, others, details, issues = [], [], [], []
    now = job_store.now()
    for number, info in items.items():
        if not re.fullmatch("[1-9][0-9]*", number):
            raise ValueError("invalid posting number")
        task = queue.get(number, {})
        key = ("saramin", number)
        item = job_store.current(db, key)
        source = json.loads(item["source"]) if item else {}
        status = task.get("status", info.get("status"))
        label = STATUS.get(status, status)
        blocked = job_store.blocked(item, now) if item else None
        if blocked:
            label = blocked
        company = clean(source.get("company") or info.get("company"))
        role = clean(source.get("role") or info.get("role"))
        link = f"[{company}](https://www.saramin.co.kr/zf_user/jobs/view?rec_idx={number})"
        deadline = clean((item["deadline"] or "")[:10] if item and item["deadline"] else info.get("deadline"))
        body = root / "collected" / "saramin" / (number + ".json")
        original = f"[정제본]({body.resolve().as_uri()})" if body.exists() else "—"
        table.append(f"| {link} | {role} | {clean(info.get('location'))} | {clean(info.get('career'))} | {deadline} | {label} | {original} |")
        if status in ISSUE_STATUSES:
            issues.append(f"- {link} · {role} · {label}")
        if status != "done":
            continue
        row = db.execute("""SELECT prediction, filename FROM reports WHERE site=? AND number=?
                            AND version=? AND profile='extended' ORDER BY filename DESC LIMIT 1""",
                         (*key, task["version"])).fetchone()
        if not row:
            issues.append(f"- {link} · {role} · 분석 기록 확인 필요")
            continue
        pred = json.loads(row["prediction"])
        resume = LABELS.get(pred["recommendation"], "직접 확인")
        decision = pred["decision"]
        excluded = blocked or ("이전 버전" if item["version"] != task["version"] else None)
        dest = summaries if not excluded and decision in ("지원", "검토 후 지원") else others
        status_text = f"{decision} · {excluded}" if excluded else decision
        if pred.get("roles"):
            visible = job_store.recommended_roles(pred) or pred["roles"]
            role = "<br>".join(clean(r["role"]) for r in visible)
            resume = "<br>".join(LABELS.get(r["recommendation"], "직접 확인") for r in visible)
            status_text = "<br>".join(r["decision"] for r in visible)
            if excluded:
                status_text += f" · {excluded}"
        dest.append(f"| {link} | {role} | {status_text} | {resume} | {deadline} | [[#공고 {number}\\|확인]] |")
        report = root / "results" / "saramin" / number / row["filename"]
        details.extend([f"### 공고 {number}", "", f"**{link} · {role}**", "",
                        f"{status_text} · {resume} · [전체 분석 JSON]({report.resolve().as_uri()})", ""])
        for position in pred.get("roles", [pred]):
            if "roles" in pred:
                label = LABELS.get(position["recommendation"], "직접 확인")
                details.extend([f"#### {clean(position['role'])} · {position['decision']} · {label}", ""])
            if position.get("track_decisions"):
                choices = " · ".join(f"{key} {value['decision']}" for key, value in position["track_decisions"].items())
                details.extend([f"{choices} ({position['selected_track']} 기준)", ""])
            note = position.get("exclusion") or position.get("hold_reason") or position.get("entry_review")
            if note:
                details.extend([clean(note), ""])
            if position.get("resume_basis_note"):
                details.extend([clean(position["resume_basis_note"]), ""])
            recommended = position["decision"] in ("지원", "검토 후 지원")
            if position.get("resume_basis") and (recommended or position.get("compared_sections")):
                details.append("**이력서 선택에 반영한 업무**" if recommended else
                               "**이력서 비교에 참고한 업무 · 지원 추천 제외**")
                for item in position["resume_basis"]:
                    details.append(f"- {clean(item['quote'])}")
                details.append("")
            levels = Counter(position.get("levels", {}).values())
            if levels:
                details.extend(["조건별 판정  " + " · ".join(f"{clean(k)} {n}건" for k, n in levels.items()), ""])
            for group, checks in position["review_queue"].items():
                if checks:
                    details.append(f"**{clean(group)}**")
                    for check in checks:
                        why = " / ".join(clean(x) for x in check.get("reasons", []))
                        details.append(f"- {clean(check['quote'])}" + (f" ({why})" if why else ""))
                    details.append("")
    header = ["| 회사 · 공고 | 직무 | 지원 의견 | 이력서 | 마감 | 상세 |", "|---|---|---|---|---|---|"]
    search = [f"# {day} 수집 결과", "", *shared, *table]
    resume = [f"# {day} 이력서 추천", "", *shared, f"## 지원 추천 및 검토 후 지원 {len(summaries)}건", "",
              *(header + summaries if summaries else ["현재 추천 공고가 없습니다."]), "",
              f"## 보류 및 추천 제외 {len(others)}건", "", "아래 이력서는 비교 결과이며 지원 추천에서 제외했습니다.", "",
              *(header + others if others else ["없음"]), "", f"## 직접 확인 {len(issues)}건", "",
              *(issues or ["없음"]), "", "## 공고별 확인 사항", "", *details]
    return search, resume


def open_jobs(root, at):
    """Use the most recent extended report of each current site/number version."""
    rows = []
    with closing(sqlite3.connect((root / "jobs.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for job in job_store.listing(db, recommendations=True, at=at):
            key = job["platform"], job["id"]
            if job["platform"] != "saramin":
                continue
            if job["deadline"]:
                end = datetime.fromisoformat(job["deadline"]).astimezone(job_store.KST)
                label = end.strftime("%Y-%m-%d %H:%M")
            else:
                text = json.loads(job_store.current(db, key)["source"])["text"]
                label = "채용 시 마감" if re.search(r"채용\s*시\s*마감", text) else (
                    "상시채용" if re.search(r"상시\s*채용", text) else "원문 확인"
                )
            url = "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=" + job["id"]
            rows.append((job["deadline"] or "9999", f"| [{clean(job['role'])}]({url}) | {label} |"))
    return [line for _, line in sorted(rows)]


def export(root, vault):
    if not (vault / "20-Areas/Career").is_dir():
        raise ValueError("Career folder missing")
    folder = vault / "20-Areas/Career/채용공고"
    base = folder.relative_to(vault).as_posix()
    paths = sorted((root / "daily").glob("????-??-??-search.json"), reverse=True)
    if not paths:
        return
    jobs = open_jobs(root, job_store.now())
    index = ["# 채용공고 목록", "", "| 직무 | 마감일 |", "|---|---|", *jobs,
             "", "## 날짜별 기록", ""]
    for path in paths:
        day = date.fromisoformat(path.name[:10]).isoformat()
        target = folder / day
        a, b = (f"{day} {part}" for part in ("수집 결과", "이력서 추천"))
        index.append(f"- {day} · [[{base}/{day}/{b}|이력서 추천]] · [[{base}/{day}/{a}|수집 결과]]")
        state_file = path.with_name(day + ".json")
        state = json.loads(state_file.read_text(encoding="utf8")) if state_file.exists() else {}
        if path != paths[0] and state.get("completed") and all((target / (name + ".md")).exists() for name in (a, b)):
            continue
        results = json.loads(path.read_text(encoding="utf8"))
        with closing(sqlite3.connect((root / "jobs.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            search, resume = snapshot(root, day, results, state, db)
        target.mkdir(parents=True, exist_ok=True)
        search[1:1] = ["", f"[[{base}/{day}/{b}|이력서 추천 보기]]"]
        resume[1:1] = ["", f"[[{base}/{day}/{a}|전체 수집 결과 보기]]"]
        write_note(target / (a + ".md"), day, search)
        write_note(target / (b + ".md"), day, resume)
    if paths:
        write_note(folder / "채용공고 목록.md", paths[0].name[:10], index)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("vault", type=Path)
    args = parser.parse_args()
    try:
        export(job_store.DATA, args.vault)
    except Exception:
        logging.basicConfig(filename=job_store.DATA / "obsidian-export.log", encoding="utf8")
        logging.exception("Obsidian export failed")
        raise
