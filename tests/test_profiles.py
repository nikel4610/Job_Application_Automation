import unittest

from src.extract_profiles import extract


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.spec = {"sections": {"projects": [[[1, 2, 2], [2, 1, 1]]]},
                     "replace": {"ExampleCorp": "[회사]"}}

    def test_selected_lines_only(self):
        result = extract([["private", "ExampleCorp test"], ["project", "private"]], self.spec)
        self.assertEqual(result["projects"], [{"pages": [1, 2], "text": "[회사] test project"}])

    def test_unexpected_contact(self):
        for value in ("abc@example.org", "010-0000-0000", "https://example.org"):
            with self.assertRaises(ValueError):
                extract([["", value], ["project"]], self.spec)

    def test_missing_lines(self):
        with self.assertRaises(ValueError):
            extract([["private"], ["project"]], self.spec)

    def test_swapped_or_changed_file(self):
        from src.extract_profiles import read_resume
        with self.assertRaisesRegex(ValueError, "PDF changed"):
            read_resume(b"changed", {"sha256": "wrong"})
