import unittest
from tests.search_probe import DOMAINS, posting_id


class SearchLinkTests(unittest.TestCase):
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
