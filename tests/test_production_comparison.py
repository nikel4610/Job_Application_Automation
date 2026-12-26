import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments import production_comparison as comparison
from src import analyze_posting as app
from src.analysis import ollama


class ComparisonTests(unittest.TestCase):
    def test_overlap_and_duplicate_are_rejected(self):
        split = {"development": list(map(str, range(4))),
                 "validation": [{"id": str(i)} for i in range(4, 16)],
                 "holdout": [{"id": str(i)} for i in range(16, 36)]}
        self.assertEqual(len(comparison.split_ids(split)), 12)
        for key in ("0", "5", "16", "../input"):
            split["validation"][0]["id"] = key
            with self.assertRaises(ValueError):
                comparison.split_ids(split)

    def test_candidate_is_local_to_single_analysis(self):
        stages = []
        original = app.MODEL

        def generate(stage, payload, schema):
            stages.append(stage)
            self.assertEqual(ollama.MODEL, "candidate")
            if stage == "extract":
                return dict(company=1, role=2, deadline=0, required=[dict(line=4, parts=["Python"])],
                            duties=[], additional=[], preferred=[], documents=[]), {}
            if stage == "match":
                return {k: dict(ids=[1], level="충족") for k in payload["conditions"]}, {}
            return dict(levels={k: "충족" for k in payload["conditions"]}, reason="검토", decision="지원"), {}

        job = {"text": "가상회사\n엔지니어\n자격요건\n- Python"}
        profiles = {r: {"experience": [{"pages": [1], "text": "Python 개발"}]} for r in app.ROLES}
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "generate", generate):
            path = comparison.run_case("candidate", job, profiles, None, None, Path(folder))
            self.assertEqual(comparison.base.read(path)["model"], "candidate")
            self.assertEqual(stages, ["extract", "match", "review"])
            with self.assertRaises(ValueError):
                comparison.run_case("candidate", {"text": ""}, profiles, None, None, Path(folder))
        self.assertEqual((app.MODEL, ollama.MODEL), (original, original))
