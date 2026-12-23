"""Search public site filters. A link is not a verified posting body."""

import http.client
import json
import os
import re
import time
from datetime import datetime
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import urlopen

from bs4 import BeautifulSoup
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

from .ingest import record_closure, store
from .sources import ClosedPosting, identity, saramin_html


def now():
    return datetime.now().astimezone().isoformat()


def read_page(url):
    with urlopen(url, timeout=20) as response:
        if urlsplit(response.geturl()).hostname != "www.saramin.co.kr":
            raise ValueError("unexpected_redirect")
        return response.read()


def saramin_url(config, code):
    return "https://www.saramin.co.kr/zf_user/jobs/list/domestic?" + urlencode(
        {
            "loc_mcd": config["region"],
            "exp_cd": "1,2",
            "exp_none": "y",
            "exp_max": config["max_years"],
            "job_type": config["job_type"],
            "cat_kewd": code,
            "sort": "RD",
            "page_count": 30,
        }
    )


API_URL = "https://oapi.saramin.co.kr/job-search"


def api_rows(config, code, token):
    params = {
        "access-key": token,
        "job_cd": code,
        "loc_mcd": config["region"],
        "job_type": config["job_type"],
        "sort": "pd",
        "count": 30,
        "start": 0,
    }
    conn = http.client.HTTPSConnection("oapi.saramin.co.kr", timeout=20)
    try:
        conn.request("GET", "/job-search?" + urlencode(params), headers={"Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("api_http_" + str(response.status))
        jobs = json.load(response)["jobs"]
    finally:
        conn.close()
    rows = []
    if int(jobs["count"]) == 0:
        return rows
    if not jobs["job"]:
        raise ValueError("invalid_api_result")
    for job in jobs["job"][:30]:
        pos = job["position"]
        level = pos["experience-level"]
        if (
            str(job["active"]) != "1"
            or str(pos["job-type"]["code"]) != str(config["job_type"])
            or not any(
                x.strip().startswith(str(config["region"])[:3])
                for x in str(pos["location"]["code"]).split(",")
            )
            or (str(level["code"]) == "2" and int(level["min"]) > config["max_years"])
        ):
            continue
        if identity(job["url"]) != ("saramin", str(job["id"])):
            raise ValueError("id_mismatch")
        rows.append(
            dict(
                url=job["url"],
                company=job["company"]["detail"]["name"],
                role=pos["title"],
                location=pos["location"]["name"],
                career=level["name"],
            )
        )
    return rows


def saramin_list(html):
    soup = BeautifulSoup(html, "html.parser")
    if not soup.select_one('#sort option[value="RD"][selected]'):
        raise ValueError("latest_sort_not_confirmed")
    cards = soup.select(".list_recruiting .list_body > .list_item")
    if not cards and not re.search(r"검색 결과가 없습니다|총\s*0\s*건", soup.get_text(" ", strip=True)):
        raise ValueError("missing_results")
    rows = []
    for card in cards[:30]:

        def field(css):
            node = card.select_one(css)
            return node.get_text(" ", strip=True) if node else ""

        link = card.select_one(".job_tit a[href]")
        if not link:
            raise ValueError("missing_job_link")
        url = urljoin("https://www.saramin.co.kr", link["href"])
        platform, number = identity(url)
        if platform != "saramin" or card.get("id") != "rec-" + number:
            raise ValueError("id_mismatch")
        rows.append(
            dict(
                url=url,
                company=field(".company_nm .str_tit"),
                role=field(".job_tit a"),
                location=field(".work_place"),
                career=field(".career"),
                listed=field(".deadlines"),
                deadline=field(".date"),
            )
        )
    return rows


def browser_links(page, selector, platform):
    links = page.locator(selector)
    links.first.wait_for(state="attached")
    if platform == "wanted" and links.count() < 30:
        links.last.scroll_into_view_if_needed()
        try:
            links.nth(29).wait_for(state="attached", timeout=5000)
        except BrowserError:
            pass
    rows = {}
    for url, text in links.evaluate_all("els => els.map(a => [a.href, a.innerText])"):
        try:
            site, number = identity(url)
        except ValueError:
            continue
        if site == platform and number not in rows and text.strip():
            rows[number] = dict(url=url, listing=text.strip())
        if len(rows) == 30:
            break
    if not rows:
        raise ValueError("missing_results")
    return list(rows.values())


def wanted(page, config):
    url = config["wanted_url"]
    if not url.startswith("https://www.wanted.co.kr/wdlist/"):
        raise ValueError("invalid_wanted_url")
    response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
    if response and response.status >= 400:
        raise ValueError("http_" + str(response.status))
    if "Request blocked" in page.locator("body").inner_text():
        raise ValueError("access_blocked")
    labels = config.get("wanted_filters")
    if (
        not labels
        or not isinstance(labels, list)
        or not all(isinstance(v, str) and v.strip() for v in labels)
    ):
        raise ValueError("missing_wanted_filters")
    for label in (*labels, f"신입~{config['max_years']}년"):
        page.get_by_role("button", name=label, exact=True).wait_for()
    page.locator('[role=radio][data-value="job.popularity_order"][aria-checked=true]').wait_for()
    return browser_links(page, 'li a[href^="/wd/"]', "wanted")


JOBKOREA = "https://www.jobkorea.co.kr/recruit/joblist?menucode=duty"


def jobkorea(page, config):
    cfg = config["jobkorea"]
    page.goto(JOBKOREA, wait_until="domcontentloaded", timeout=30000)
    if "jkconfirm" in page.url.lower() or "보안문자" in page.locator("body").inner_text():
        raise ValueError("verification_required")
    page.locator('label[for="duty_step1_' + cfg["parent"] + '"]').click()
    for code in cfg["roles"]:
        page.locator('label[for="duty_step2_' + code + '"]').click()
    for key in ("career1", "career8", "jobtype" + str(cfg["employment"]), "local_" + cfg["region"]):
        box = page.locator("#" + key)
        if not box.is_checked():
            box.press("Space")
        if not box.is_checked():
            raise ValueError("filter_not_selected")
    for label, value in (("최소경력", 1), ("최대경력", config["max_years"])):
        box = page.get_by_role("textbox", name=label, exact=True)
        box.fill(str(value))
        box.press("Tab")
        if box.input_value() != str(value):
            raise ValueError("experience_not_selected")
    page.get_by_role("button", name="선택된 조건 검색하기", exact=True).press("Enter")
    page.wait_for_load_state("networkidle", timeout=15000)
    page.get_by_role("heading", name="채용공고 리스트", exact=True).wait_for(state="attached")
    page.locator("select option:checked").filter(has_text="추천순").first.wait_for(state="attached")
    return browser_links(page, 'table tbody tr a[href*="GI_Read" i]', "jobkorea")


def browser_search(site, config):
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(locale="ko-KR")
            page.set_default_timeout(10000)
            return {"wanted": wanted, "jobkorea": jobkorea}[site](page, config)
        finally:
            browser.close()


def fetch_details(items, limit, data):
    folder = data / "discovery" / "sources" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    for item in items:
        if limit <= 0:
            break
        if item["platform"] != "saramin" or item["status"] != "needs_body":
            continue
        number = item["id"]
        url = "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=" + number
        limit -= 1
        time.sleep(1.5)
        try:
            try:
                html = read_page(url)
            except (http.client.RemoteDisconnected, TimeoutError):
                time.sleep(3)
                html = read_page(url)
            if b"jobsViewDetail_" not in html:
                raise ValueError("missing_body")
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / (number + ".html")
            path.write_bytes(html)
            item["source"] = str(path.relative_to(data))
            row = saramin_html(path, mixed=item["career"].endswith("정규직 외"))
            if "regular_evidence" in row:
                if not row["regular_evidence"]:
                    item.update(status="review_employment", reason="regular_role_unconfirmed")
                    continue
                item["regular_evidence"] = row.pop("regular_evidence")
            location = re.search(r"^근무지역\n(.+)$", row["text"], re.M)
            if location and "서울" not in location[1] and re.match(
                r"경기|인천|제주|부산|대전|대구|광주|울산|세종|강원|충[남북]|전[남북]|경[남북]", location[1]
            ):
                item.update(status="excluded", reason="outside_seoul")
                continue
            item["status"], item["possible_reposts"] = store(row, data / "collected")
            item["images_to_review"] = row["images_to_review"]
        except ClosedPosting as exc:
            record_closure(data / "collected", exc.number)
            item["status"] = "closed"
        except (OSError, ValueError) as exc:
            item.update(status="detail_error", reason=str(exc))
            if isinstance(exc, HTTPError) and exc.code in (403, 429):
                break


def discover(config, sites, details, data):
    found, searches = {}, []
    token = os.environ.get("SARAMIN_ACCESS_KEY", "").strip()
    split = data / "evaluation_split.json"
    reserved = (
        {str(r["id"]) for r in json.loads(split.read_text(encoding="utf-8-sig"))["holdout"]}
        if split.exists()
        else set()
    )
    for platform in dict.fromkeys(sites):
        codes = config["job_codes"] if platform == "saramin" else [None]
        for code in codes:
            url = (
                saramin_url(config, code)
                if platform == "saramin"
                else (JOBKOREA if platform == "jobkorea" else config["wanted_url"])
            )
            run = dict(platform=platform, code=code, url=url, time=now(), method="site")
            searches.append(run)
            try:
                if platform == "saramin":
                    if len(searches) > 1:
                        time.sleep(1.5)
                    if token:
                        try:
                            rows = api_rows(config, code, token)
                            run.update(method="api", url=API_URL)
                        except (
                            OSError,
                            ValueError,
                            KeyError,
                            TypeError,
                            http.client.HTTPException,
                        ) as exc:
                            # Never log URLs or response bodies containing credentials.
                            run["api_error"] = type(exc).__name__
                            token = ""
                    if not token:
                        rows = saramin_list(read_page(url))
                else:
                    rows = browser_search(platform, config)
                run.update(status="ok" if rows else "empty", count=len(rows))
                for rank, row in enumerate(rows, 1):
                    site, number = identity(row["url"])
                    if site != platform:
                        raise ValueError("platform_mismatch")
                    if platform == "saramin" and number in reserved:
                        continue
                    known = (data / "collected" / site / (number + ".json")).exists()
                    if site == "saramin":
                        known |= (data / "postings" / (number + ".json")).exists()
                    item = found.setdefault(
                        (site, number),
                        dict(
                            **row,
                            platform=site,
                            id=number,
                            collected_at=now(),
                            status="known" if known else "needs_body",
                            ranks=[],
                        ),
                    )
                    item["ranks"].append(dict(code=code, rank=rank))
            except (OSError, ValueError, BrowserError, http.client.HTTPException) as exc:
                run.update(status="error", reason=str(exc).splitlines()[0][:180])
                if isinstance(exc, HTTPError) and exc.code in (403, 429):
                    break
    items = list(found.values())
    if not any(r["platform"] == "saramin" and r["status"] == "error" for r in searches):
        fetch_details(items, details, data)
    return dict(searches=searches, items=items)
