import unittest

from experiments import score_production as score


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.gold = dict(required=[dict(line=3, level="충족", evidence=[[1, 2], [3]])],
                         preferred=[dict(line=5, end=6, level="확인 필요", evidence=[])],
                         resume="automation", decision="검토 후 지원")
        self.report = dict(
            raw_extraction=dict(required=[dict(line=3), dict(line=3)]),
            raw_review=dict(decision="보류", levels={"a": "충족"}),
            prediction=dict(required=[dict(line=3)], preferred=[dict(line=5), dict(line=6)],
                            decision="검토 후 지원", recommendation="automation"),
            evidence=dict(conditions={"a": dict(line=3, model_ids=[1], ids=[1, 2], final="충족")}),
        )

    def test_failed_cases_stay_in_denominators(self):
        s = score.summarize([score.evaluate(self.gold, {})])
        for k in ("required", "recommendation"):
            self.assertEqual(s[k]["fn"], 1)
            self.assertIsNone(s[k]["precision"])
            self.assertEqual(s[k]["f1"], 0)
        self.assertIsNone(s["unsupported"])
        self.assertEqual(s["missed_full"], 1)

    def test_duplicate_continuation_and_compound_evidence(self):
        raw = score.summarize([score.evaluate(self.gold, self.report, True)])
        final = score.summarize([score.evaluate(self.gold, self.report)])
        self.assertEqual(raw["required"]["fp"], 1)
        self.assertEqual(raw["unsupported"], 1)
        self.assertEqual(raw["recommendation"]["fn"], 1)
        self.assertEqual(final["preferred"]["fp"], 0)
        self.assertEqual(final["unsupported"], 0)
        self.assertEqual(final["recommendation"]["f1"], 1)
        self.assertEqual(final["evidence"], 1)
        self.report["evidence"]["conditions"]["a"]["ids"] = [3]
        self.assertEqual(score.evaluate(self.gold, self.report)["counts"]["evidence_ok"], 1)

    def test_wrong_grade_and_unmatched_claim(self):
        self.report["evidence"]["conditions"]["b"] = dict(line=5, final="충족", ids=[1])
        self.report["evidence"]["conditions"]["c"] = dict(line=8, final="충족", ids=[1])
        s = score.summarize([score.evaluate(self.gold, self.report)])
        self.assertAlmostEqual(s["unsupported"], 2/3)

    def test_rank(self):
        def item(f1, bad, failures, median):
            return ("qwen3.5:9b", dict(final=dict(recommendation=dict(f1=f1), unsupported=bad),
                                      performance=dict(failures=failures, median=median)))
        rows = [item(1, 0.3, 1, 4), item(1, 0.3, 1, 5), item(1, 0.3, 2, 2),
                item(1, 0.4, 0, 1), item(1, None, 0, 1), item(0, 0, 0, 1)]
        self.assertEqual(sorted(reversed(rows), key=score.rank), rows)
