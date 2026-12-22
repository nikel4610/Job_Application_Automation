"""Search public job links only. Run python -m experiments.search_probe ddgs_run yahoo,mojeek
or python -m experiments.search_probe sx sx_run yahoo using isolated data/experiments/job_search packages.
Use a fresh run name to preserve previous observations.
Replay saved Yahoo diagnostics with python -m experiments.search_probe replay FILE.jsonl
"""
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1] / 'data' / 'experiments' / 'job_search'
DOMAINS = ('saramin.co.kr', 'jobkorea.co.kr', 'wanted.co.kr')


def search_terms():
    lines = (ROOT / 'terms.txt').read_text(encoding='utf-8-sig').splitlines()
    terms = list(dict.fromkeys(t.strip() for t in lines if t.strip()))
    if not terms:
        raise ValueError('No search terms')
    return terms


def posting_id(url, domain):
    u = urlsplit(url)
    if u.scheme not in ('http', 'https') or not ('.' + (u.hostname or '')).endswith('.' + domain):
        return None
    if domain == 'saramin.co.kr':
        if u.path.rstrip('/') not in ('/job-search/view', '/zf_user/jobs/view', '/zf_user/jobs/relay/view'):
            return None
        key = parse_qs(u.query).get('rec_idx', [''])[0]
        return key if re.fullmatch('[0-9]+', key) else None
    pattern = r'/Recruit/GI_Read/([0-9]+)' if domain == 'jobkorea.co.kr' else r'/wd/([0-9]+)'
    match = re.fullmatch(pattern + '/?', u.path, re.I)
    return match[1] if match else None


def classify_response(row):
    """Classify a saved Yahoo response. A DDGS exception alone cannot prove absence."""
    domain = row.get('platform')
    if row.get('http') != 200 or domain not in DOMAINS:
        return 'unknown'
    if any(posting_id(r.get('url', ''), domain) for r in row.get('results', [])):
        return 'found'
    visible = row.get('visible', {})
    if any(posting_id(r.get('url', ''), domain) == key for key, r in visible.items()):
        if row.get('matched') == 0 and row.get('error') == 'No results found.':
            return 'missed'
        return 'unknown'
    if (row.get('empty') is True and row.get('matched') == 0
            and row.get('visible') == {} and not row.get('results')
            and row.get('error') in (None, 'No results found.')):
        return 'empty'
    return 'unknown'


def measure(name, search):
    if not re.fullmatch(r'[a-z0-9_]+', name):
        raise ValueError(name)
    terms = search_terms()
    dest = ROOT / (name + '.jsonl')
    with dest.open('x', encoding='utf8') as out:
        for term in terms:
            for domain in DOMAINS:
                q = f'site:{domain} {term}'
                row = dict(query=q, time=datetime.now().astimezone().isoformat())
                start = time.monotonic()
                try:
                    urls = search(q)
                    ids = sorted({k for u in urls if (k := posting_id(u, domain))})
                    row.update(count=len(urls), ids=ids, urls=urls)
                    if hasattr(search, "errors"):
                        row["engine_errors"] = search.errors
                except Exception as exc:
                    row['error'] = type(exc).__name__ + ': ' + str(exc)[:110]
                row['seconds'] = round(time.monotonic()-start, 2)
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                print(domain, row.get('count'), len(row.get('ids', [])), row.get('error',''), flush=True)
                time.sleep(2)


def searx_search(names):
    sys.path[:0] = [str(ROOT / d) for d in ('sxlib', 'searxng')]
    from flask import Flask
    app = Flask(__name__)
    import searx.search as sx
    from searx.search.models import EngineRef, SearchQuery
    engines = [dict(e, disabled=False, timeout=10) for e in sx.settings['engines']
               if e['name'] in names]
    sx.initialize(engines, enable_metrics=False)
    print([e['name'] for e in engines], list(sx.PROCESSORS.keys()), flush=True)
    def search(q):
        refs = [EngineRef(e['name'], 'general') for e in engines]
        with app.test_request_context('/search'):
            result = sx.Search(SearchQuery(q, refs, lang='ko-KR', safesearch=1)).search()
        search.errors = [str(e) for e in result.unresponsive_engines]
        print(search.errors, flush=True)
        return [r.url for r in result.get_ordered_results() if r.url][:10]
    return search


if __name__ == '__main__':
    if sys.argv[1] == 'replay':
        with Path(sys.argv[2]).open(encoding='utf-8-sig') as source:
            print(dict(Counter(classify_response(json.loads(line)) for line in source)))
    elif sys.argv[1] == 'sx':
        measure(sys.argv[2], searx_search(sys.argv[3].split(',')))
    else:
        sys.path.insert(0, str(ROOT / 'packages'))
        from ddgs import DDGS
        client = DDGS(timeout=10)
        measure(sys.argv[1], lambda q: [r['href'] for r in client.text(
            q, region='kr-ko', max_results=10, backend=sys.argv[2])])
