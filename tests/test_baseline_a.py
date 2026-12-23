import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from experiments import baseline_a as run
from experiments import score_baseline as scoring


class SingleCallTests(unittest.TestCase):
    def setUp(self):
        self.job = {"text": "회사\n직무\nSQL\n경력\n마감",
                    "reference": {"required": [3, 4], "preferred": [], "documents": []},
                    "manual": {"reason": "private-decision"}}
        self.rubric = {"items": {"1": [5, 3, [7]]}, "minimum_fail": ["1"]}
        self.prediction = {"company": 1, "role": 2, "deadline": 5,
                           "required": [{"line": 3, "level": "충족", "refs": [7]}],
                           "preferred": [], "documents": [], "decision": "지원",
                           "resume": "B", "reason": "test"}

    def score(self, stop="stop"):
        reply = {"model": "local", "done_reason": stop, "response": json.dumps(self.prediction)}
        result = {"raw": json.dumps(reply), "status": 200, "seconds": 1, "id": "1", "model": "local"}
        return scoring.score(result, self.job, self.rubric)

    def test_prompt_contains_text_only(self):
        profiles = {k: {"x": [{"text": f"{i}-{n}", "pages": [5]} for n in range(24)]}
                    for i, k in enumerate(("automation", "data_engineer"))}
        request = run.inputs(profiles, self.job)
        self.assertIn("1: 0-0\n", request)
        self.assertIn("48: 1-23\n", request)
        for forbidden in ("manual", "reference", "private-decision", "data_engineer", "automation", "pages"):
            self.assertNotIn(forbidden, request)

    def test_split_overlap_rejected_before_reading_data(self):
        split = {"validation": [{"id": str(i)} for i in range(12)], "development": [],
                 "holdout": [{"id": "1"}]}
        with patch.object(run, "read", return_value=split) as loader, self.assertRaises(ValueError):
            run.prepare()
        loader.assert_called_once()

    def test_positive_with_wrong_citation(self):
        self.prediction["required"][0]["refs"] = [2]
        self.assertEqual(self.score()["probe"], "wrong_source")

    def test_negative_and_missing_are_distinct(self):
        self.rubric["items"]["1"][2] = []
        self.assertEqual(self.score()["probe"], "over")
        self.prediction["required"] = []
        self.assertEqual(self.score()["probe"], "missing")

    def test_length_is_never_salvaged(self):
        row = self.score("length")
        self.assertEqual(row["required"], [0, 0, 2])
        self.assertIsNone(row["decision"])
        self.assertEqual(row["status"], "length")

    def test_duplicate_and_invalid_indices(self):
        self.prediction["required"].extend([{"line": 3, "level": "충족", "refs": [0]},
                                             {"line": 99, "level": "충족", "refs": []}])
        row = self.score()
        self.assertEqual(row["probe"], "ambiguous")
        self.assertEqual(row["bad_refs"], 1)
        self.assertEqual(row["bad_sources"], 1)
        self.assertEqual(row["required"], [1, 2, 1])
        self.assertEqual(row["unreferenced_full"], 2)

    def test_failed_attempts_change_recall_not_decisions(self):
        self.prediction["required"].append({"line": 4, "level": "확인필요", "refs": []})
        summary = scoring.summarize([self.score(), self.score("length")])
        self.assertAlmostEqual(summary["combined"]["f1"], 2 / 3)
        self.assertEqual(summary["valid_combined"]["f1"], 1.0)
        self.assertEqual(summary["tenure"], {"지원": 1})

    def test_exactly_one_prompt_per_pair_and_resume(self):
        sent = []

        def fake_info(endpoint, body=None):
            if endpoint == "tags":
                return {"models": [{"name": m, "digest": m, "details": {}} for m in run.MODELS]}
            if endpoint == "ps":
                return {"models": []}
            if endpoint == "generate":
                self.assertNotIn("prompt", body)
            return {}

        def fake_api(endpoint, body):
            sent.append(body["prompt"])
            return 200, b'{"done_reason":"length"}'

        with TemporaryDirectory() as tmp, patch.object(run, "info", fake_info), \
                patch.object(run, "api", fake_api), patch.object(run, "prepare", return_value={"1": "a", "2": "b"}):
            for _ in range(2):
                run.run(Path(tmp), run.MODELS[:2])
        self.assertEqual(sent, ["a", "b", "a", "b"])


    def test_schema_failure_is_not_a_vote(self):
        self.prediction["decision"] = "invalid"
        row = self.score()
        self.assertEqual(row["status"], "invalid_schema")
        self.assertEqual(row["probe"], "missing")
        self.assertIsNone(row["decision"])

    def test_do_not_accept_wrong_model(self):
        with self.assertRaises(ValueError):
            scoring.parse({"model": "X", "status": 200, "raw": '{"model":"Y"}'})

    def test_unchanged_scored_result(self):
        first = self.score()
        self.assertEqual((first["decision"], first["resume"]), ("지원", "B"))
        self.assertEqual(first["probe"], "supported")
        self.assertEqual(first["refs"], [7])
