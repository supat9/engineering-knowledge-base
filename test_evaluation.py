from collections import Counter
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import evaluation
import kb


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads((kb.ROOT / "eval.json").read_text(encoding="utf-8"))
        self.sections = {s.source: s for d in kb.load_handbook(include_uploads=False) for s in d["sections"]}
        self.case = self.cases[0]
        self.expected = self.sections[self.case["source"]]
        self.other = next(s for s in self.sections.values() if s != self.expected)
        self.generate = Mock(return_value=("Engineering manager", [self.expected]))
        self.judge = Mock(return_value='{"correct":true,"grounded":true,"reason":"OK"}')

    def score(self, case=None):
        return evaluation.score(case or self.case, [self.expected, self.other],
                                "gemini", "answer", "judge", self.generate, self.judge)

    def test_dataset(self):
        self.assertEqual(len(set(c["question"] for c in self.cases)), 64)
        self.assertEqual(set(c["source"] for c in self.cases), set(self.sections) | {None})
        for lang in ("th", "en"):
            group = [c for c in self.cases if c["language"] == lang]
            self.assertEqual(Counter(bool(c["source"]) for c in group), {True: 24, False: 8})
            for c in group:
                self.assertEqual(bool(c["source"]), bool(c["reference"]))

    def test_judge_sees_only_cited_evidence(self):
        self.assertEqual(self.score()["outcome"], "pass")
        args = self.judge.call_args.args
        self.assertEqual(args[1], "judge")
        self.assertNotIn(self.other.passage, args[3])
        self.assertIn(self.expected.passage, args[3])

    def test_wrong_or_extra_citation(self):
        for citations in ([self.other], [self.expected, self.other]):
            self.generate.return_value = ("Engineering manager", citations)
            row = self.score()
            self.assertFalse(row["citation_exact"])
            self.assertEqual(row["outcome"], "fail")

    def test_incomplete_or_ungrounded(self):
        for correct, grounded in [(False, True), (True, False)]:
            self.judge.return_value = json.dumps(dict(correct=correct, grounded=grounded, reason="error"))
            self.assertEqual(self.score()["outcome"], "fail")

    def test_abstention_denominators(self):
        unknown = self.cases[-1]
        hallucination = self.score(unknown)
        self.generate.return_value = ("", [])
        refused = self.score(unknown)
        missed = self.score()
        no_match = evaluation.score(unknown, [], "gemini", "a", "j", self.generate, self.judge)
        self.generate.side_effect = evaluation.InvalidAnswer("bad citation")
        invalid = self.score(unknown)
        self.judge.assert_not_called()
        scores = evaluation.metrics([hallucination, refused, missed, no_match, invalid])
        self.assertEqual(scores["No answer (unsupported, including no match)"], (2, 4))
        self.assertEqual(scores["Model abstention (unsupported with matches)"], (1, 3))
        self.assertEqual(scores["Hallucination (unsupported with matches)"], (1, 3))
        self.assertEqual(scores["Answer correctness"], (0, 1))
        self.assertEqual(scores["Invalid response"], (1, 5))

    def test_invalid_grade_and_provider_failure(self):
        self.judge.return_value = '{"correct":"false","grounded":true,"reason":"bad"}'
        with self.assertRaisesRegex(RuntimeError, "judge"):
            self.score()
        self.generate.side_effect = RuntimeError("quota")
        with self.assertRaisesRegex(RuntimeError, "quota"):
            self.score()

    def test_thinking_level_is_sent_only_for_tested_answer_models(self):
        text = '{"answer":"Manager","citations":["S1"]}'
        reply = {"candidates": [{"content": {"parts": [{"text": text}]}}]}
        with patch("kb.model_request", return_value=reply) as request:
            kb.generate_answer("Who?", [self.expected], "gemini", kb.DEFAULT_MODELS["gemini"])
            config = request.call_args.args[2]["generationConfig"]
            self.assertEqual(config["thinkingConfig"], {"thinkingLevel": "LOW"})
            kb.generate_answer("Who?", [self.expected], "gemini", "another-model")
            self.assertNotIn("thinkingConfig", request.call_args.args[2]["generationConfig"])
            kb.request_answer("gemini", kb.DEFAULT_MODELS["gemini"], {}, "Judge this")
            self.assertNotIn("thinkingConfig", request.call_args.args[2]["generationConfig"])

    def test_cli_all_cases(self):
        def reply(provider, model, schema, prompt, **kwargs):
            if schema == evaluation.JUDGE_SCHEMA:
                return self.judge.return_value
            data = json.loads(prompt)
            self.assertNotIn("reference", data)
            if data["question"] == self.case["question"]:
                return '{"answer":"Manager","citations":["S99"]}'
            return '{"answer":"Mock","citations":["S1"]}'

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            args = ["kb.py", "eval", "--answers", "--report", str(path)]
            with patch("sys.argv", args), patch("kb.request_answer", side_effect=reply), patch("sys.stdout", new_callable=io.StringIO) as out:
                kb.main()
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 64)
            self.assertEqual(rows[0]["outcome"], "invalid_response")
            self.assertIn("TH (32 questions)", out.getvalue())
            self.assertIn("EN (32 questions)", out.getvalue())
            self.assertIn("unsupported_answer", {r["outcome"] for r in rows})
            self.assertIn("pass", {r["outcome"] for r in rows})
