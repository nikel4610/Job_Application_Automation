import unittest

from experiments.final_comparison import validate


class FinalComparisonTests(unittest.TestCase):
    def setUp(self):
        self.keys = [str(i) for i in range(1, 21)]
        self.labels = {key: [dict(role="job", decision="보류", resume="automation", reason="evidence",
                                  duties=[dict(line=2)], required=[], preferred=[])] for key in self.keys}

    def test_only_complete_reserved_set(self):
        validate(self.keys, set(self.keys), set(), self.labels)
        with self.assertRaises(ValueError):
            validate(self.keys, set(self.keys[1:]), set(), self.labels)
        with self.assertRaises(ValueError):
            validate(self.keys, set(self.keys), {"1"}, self.labels)
        with self.assertRaises(ValueError):
            validate(self.keys[:-1] + ["1"], set(self.keys), set(), self.labels)

    def test_no_empty_or_repeated_roles(self):
        for bad in ([], self.labels["1"] * 2, [dict(self.labels["1"][0], duties=[])]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate(self.keys, set(self.keys), set(), {**self.labels, "1": bad})

    def test_overlapping_annotation(self):
        self.labels["1"][0]["preferred"] = [dict(line=2)]
        with self.assertRaises(ValueError):
            validate(self.keys, set(self.keys), set(), self.labels)
