import unittest

from experiments import score_recent as score


class RecentTests(unittest.TestCase):
    def test_merged_decision_is_not_two_recommendations(self):
        gold = [dict(role="a"), dict(role="b")]
        report = dict(prediction=dict(decision="지원"))
        self.assertEqual(score.by_role(report, gold), {})
        self.assertEqual(score.by_role(report, gold[:1]), {"a": report})

    def test_child_offsets_are_scoped_to_each_role(self):
        job = {"text": "\n".join(["공통"] * 10 + ["직무A", "업무", "지원자격", "직무B", "업무", "지원자격"])}
        role = {"text": "\n".join(["공통"] * 10 + ["업무", "지원자격"]),
                "prediction": {"source_lines": [14, 16], "required": [{"line": 12}]},
                "raw_extraction": {"duties": [{"line": 11}]},
                "evidence": {"conditions": {"x": {"line": 11}}}}
        result = score.remap(role, job)
        self.assertEqual(result["raw_extraction"]["duties"][0]["line"], 15)
        self.assertEqual(result["prediction"]["required"][0]["line"], 16)
        self.assertEqual(result["evidence"]["conditions"]["x"]["line"], 15)
        self.assertEqual(role["evidence"]["conditions"]["x"]["line"], 11)

    def test_duty_continuation_counts_once(self):
        label = dict(required=[], preferred=[], duties=[dict(line=5, end=6, level="확인 필요", evidence=[])],
                     decision="보류", resume="확인 필요")
        item = score.evaluate(label, {"prediction": {"duties": [{"line": 5}, {"line": 6}]}}, False)
        self.assertEqual(score.aggregate([item])["duties"]["f1"], 1)
