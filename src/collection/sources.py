"""Validate manual input and extract visible posting text from saved pages."""

import json
import re
import unicodedata
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup


class ClosedPosting(ValueError):
    def __init__(self, number):
        self.number = number
        super().__init__("closed")


def identity(url):
    u = urlsplit(url)
    host = u.hostname or ""
    if u.scheme not in ("http", "https") or u.username is not None:
        raise ValueError("invalid_url")
    path = u.path.rstrip("/")
    if host in ("saramin.co.kr", "www.saramin.co.kr", "m.saramin.co.kr") and path in (
        "/job-search/view",
        "/zf_user/jobs/view",
        "/zf_user/jobs/relay/view",
    ):
        ids = parse_qs(u.query).get("rec_idx", [])
        if len(ids) == 1 and re.fullmatch("[1-9][0-9]*", ids[0]):
            return "saramin", ids[0]
    for platform, domain, pattern in (
        ("jobkorea", "jobkorea.co.kr", r"/Recruit/GI_Read/([1-9][0-9]*)"),
        ("wanted", "wanted.co.kr", r"/wd/([1-9][0-9]*)"),
    ):
        match = re.fullmatch(pattern, path, re.I)
        if host in (domain, "www." + domain, "m." + domain) and match:
            return platform, match[1]
    raise ValueError("unsupported_posting_url")


def clean(text):
    return "\n".join(" ".join(s.split()) for s in text.splitlines() if s.strip())


def normalize(row):
    if not isinstance(row, dict):
        raise ValueError("invalid_posting")
    for key in ("url", "text"):
        if not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError("missing_" + key)
    platform, number = identity(row["url"])
    stamp = row.get("collected_at", datetime.now().astimezone().isoformat())
    if datetime.fromisoformat(stamp).tzinfo is None:
        raise ValueError("timezone_required")
    text = clean(row["text"])
    lines = text.splitlines()
    company = clean(row.get("company", lines[0]))
    role = clean(row.get("role", lines[1] if len(lines) > 1 else ""))
    if (
        not company
        or not role
        or "\n" in company + role
        or (len(lines) < 3 and not all(row.get(k) for k in ("company", "role")))
    ):
        raise ValueError("missing_company_or_role")
    header = [company, role]
    if lines[:2] != header:
        lines = header + lines
    if len(lines) < 3:
        raise ValueError("missing_body")
    return dict(
        platform=platform,
        id=number,
        url=row["url"],
        collected_at=stamp,
        company=company,
        role=role,
        text="\n".join(lines),
    )


def saramin_html(path):
    soup = BeautifulSoup(path.read_text(encoding="utf-8-sig"), "html.parser")
    body = soup.select_one(".jv_detail .user_content")
    summary = soup.select_one(".jv_summary")
    apply = soup.select_one(".jv_howto")
    if not body or not apply:
        raise ValueError("incomplete_page")
    match = re.search(r"\bjobsViewDetail_([1-9][0-9]*)\b", " ".join(body.get("class", [])))
    if not match:
        raise ValueError("missing_identity")
    number = match[1]
    if path.stem.isdigit() and number != path.stem:
        raise ValueError("id_mismatch")
    how = " ".join(apply.stripped_strings)
    if re.search(r"마감된 공고|접수 마감된|접수 종료", how):
        raise ClosedPosting(number)
    if not summary or not soup.title:
        raise ValueError("incomplete_page")
    title = re.match(r"\[(.+?)\]\s*(.+?)\s*-\s*사람인$", soup.title.get_text(strip=True))
    if not title:
        raise ValueError("missing_identity")
    role = re.sub(r"\((?:D-\d+|채용시 마감|오늘 마감|마감)\)$", "", title[2]).strip()
    lines = [title[1], role]
    fields = list(summary.stripped_strings)
    for key in ("경력", "학력", "근무형태", "근무지역"):
        if key in fields and fields.index(key) + 1 < len(fields):
            lines.extend((key, fields[fields.index(key) + 1]))
    for tag in body.select("script,style,noscript"):
        tag.decompose()
    for tag in body.select("p,div,li,tr,td,th,h1,h2,h3,h4,h5,br,dt,dd"):
        tag.insert_before("\n")
        tag.insert_after("\n")
    detail = clean(body.get_text())
    if (
        not re.search(r"업무|자격|담당|모집|지원요건|채용분야|Responsibilities", detail, re.I)
        or len(detail) < 60
    ):
        raise ValueError("manual_body_required")
    deadline = re.search(r"마감일\s*\d{4}\.\d+\.\d+\s*\d+:\d+|채용\s*시\s*마감|상시\s*채용", how)
    if not deadline or "지원방법" not in how:
        raise ValueError("check_application_status")
    method = re.split(r"담당자|마감일은|닫기", how[how.index("지원방법") :])[0]
    lines.extend([detail, deadline[0], method])
    text = re.sub(r"[\w.+-]+@[\w.-]+|0\d{1,2}-\d{3,4}-\d{4}", "[연락처]", "\n".join(lines))
    source = path.with_suffix(".json")
    stamp = datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat()
    url = "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=" + number
    if source.exists():
        meta = json.loads(source.read_text(encoding="utf-8-sig"))
        if identity(meta["url"]) != ("saramin", number):
            raise ValueError("id_mismatch")
        url, stamp = meta["url"], meta.get("collected_at", stamp)
    row = normalize(dict(url=url, text=text, collected_at=stamp))
    row["images_to_review"] = len(body.select("img"))
    return row


def signature(row):
    def key(value):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).casefold())

    return key(re.sub(r"\(주\)|㈜|주식회사", "", row["company"])), key(row["role"])
