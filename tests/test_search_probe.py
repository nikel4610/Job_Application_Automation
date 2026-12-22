import unittest

from experiments.search_probe import DOMAINS, posting_id


class SearchLinkTests(unittest.TestCase):
    def test_search_response(self):
        from experiments.search_probe import classify_response
        domain = DOMAINS[2]
        row = dict(http=200, matched=0, empty=False, visible={}, platform=domain,
                   error="No results found.")
        self.assertEqual(classify_response(row), "unknown")
        row["empty"] = True
        self.assertEqual(classify_response(row), "empty")
        row["visible"] = {"12": {"url": "https://unwanted.co.kr/wd/12"}}
        self.assertEqual(classify_response(row), "unknown")
        row["visible"]["12"]["url"] = "https://wanted.co.kr/wd/12"
        self.assertEqual(classify_response(row), "missed")
        self.assertEqual(classify_response(dict(row, http=429)), "unknown")
        self.assertEqual(classify_response(dict(row, results=list(row["visible"].values()))), "found")

    def test_platform_ids(self):
        for domain, path in zip(DOMAINS, ('/zf_user/jobs/relay/view?rec_idx=12&ref=x',
                                           '/Recruit/GI_Read/12?src=x', '/wd/12')):
            self.assertEqual(posting_id('https://www.' + domain + path, domain), '12')
        self.assertEqual(posting_id('https://m.saramin.co.kr/job-search/view?rec_idx=12', DOMAINS[0]), '12')

    def test_non_posting_links(self):
        for url in ('https://unwanted.co.kr/wd/12', 'https://wanted.co.kr/wdlist/12',
                    'https://www.wanted.co.kr/wd/12/subpage', 'https://wanted.co.kr.example/wd/12'):
            self.assertIsNone(posting_id(url, DOMAINS[2]))
        self.assertIsNone(posting_id('https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=x', DOMAINS[0]))
