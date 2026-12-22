import unittest

from experiments.score_resume_order import compare, condition


class OrderTests(unittest.TestCase):
    def test_document_identity(self):
        for left, right in (("A", "B"), ("B", "A")):
            self.assertEqual(compare(left, right), "same")
            self.assertEqual(compare(left, left), "changed")
            self.assertEqual(compare(left, "판단불가"), "undecided")
            self.assertEqual(compare(None, right), "failed")

    def test_missing_is_not_a_negative(self):
        row = {"line": 4, "level": "확인필요"}
        for rows, expected in [([], "missing"), ([row], "확인필요"), ([row, row], "duplicate")]:
            self.assertEqual(condition({"required": rows}, "required", 4), expected)
        self.assertEqual(condition({}, "required", 4), "failed")
