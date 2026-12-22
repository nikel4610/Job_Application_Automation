import unittest
from unittest.mock import patch

from experiments import stage_comparison as exp
from experiments.score_stages import probe, source_numbers


class StageTests(unittest.TestCase):
    def test_common_evidence(self):
        row = {"text": "shared", "pages": [1]}
        profiles = {role: {"experience": [row]} for role in exp.app.ROLES}
        sources = source_numbers(profiles)
        self.assertEqual(sources, {1: [1, 2]})
        task = dict(group="required", line=3, ids=[1], review_level="충족", final="확인 필요")
        tasks = {"one": task}
        self.assertEqual(probe(tasks, 3, [2], sources, False), "supported")
        self.assertEqual(probe(tasks, 3, [], sources, False), "over")
        self.assertEqual(probe(tasks, 3, [], sources, True), "cautious")
        self.assertEqual(probe(tasks, 3, [1], sources, True), "under")
        self.assertEqual(probe(tasks, 1, [], sources, True), "missing")
        tasks["two"] = task
        self.assertEqual(probe(tasks, 3, [], sources, True), "ambiguous")

    def test_treatment(self):
        app = exp.app
        original = app.generate

        def analyze(*args):
            self.assertEqual(app.generate("extract", {}, {}), ({"role": 1}, {}))
            task = {"part": "Python", "candidates": {1: ["Python"]}}
            app.generate("match", {"conditions": {"k": task}}, {})
            entries = [{"text": "Python", "sources": [{"section": "experience"}]},
                       {"text": "other", "sources": []}]
            return task["candidates"], app.grounded_refs(task, [2], entries)

        with patch.object(app, "analyze", analyze), patch.object(app, "generate") as mock:
            self.assertEqual(exp.run_case({}, {"role": 1}, {}, {}, None, False), ({}, [2]))
            self.assertEqual(exp.run_case({}, {"role": 1}, {}, {}, None, True), ({1: ["Python"]}, [1, 2]))
            self.assertEqual(mock.call_count, 2)
        self.assertIs(app.generate, original)
