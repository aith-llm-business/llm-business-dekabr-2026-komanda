from unittest import TestCase
from unittest.mock import patch

from benchmark import ROOT, cases, load_corpus, normalize_usage, run_case
from report import percentile, total


class Experiment(TestCase):
    def setUp(self):
        self.case = cases()[0]
        self.corpus = load_corpus(ROOT/"data"/"corpus.json")

    def test_paired_runs_have_distinct_ids(self):
        self.assertEqual(len({case["id"] for case in cases()}),42)

    def test_lookups_and_retries(self):
        usage={"prompt_tokens":12,"completion_tokens":3,"cost":.001}
        def answer(text):
            return {"choices":[{"message":{"content":text}}],"usage":usage}
        with patch("benchmark.call",side_effect=[answer('{"p":"17"}'),answer('{"p":"1"}')]), \
                patch("benchmark.sleep"):
            result=run_case(self.case,self.corpus,"m","unused","secret","Disputa")
        self.assertEqual(result["calls"],2)
        self.assertTrue(result["solved"])
        self.assertEqual(total(a["total"] for a in result["attempts"]),30)
        self.assertEqual(total(a["provider_cost_usd"] for a in result["attempts"]),.002)
        self.assertNotIn("secret",str(result))

    def test_empty_context_does_not_call_api(self):
        case=next(c for c in cases() if not c["query"].strip())
        with patch("benchmark.call") as external:
            row=run_case(case,self.corpus,"m","unused")
        external.assert_not_called()
        self.assertEqual(row["outcome"],"clarification")

    def test_missing_values_are_not_zero(self):
        self.assertIsNone(total([1,None,2]))
        self.assertIsNone(normalize_usage({},True)["provider_cost_usd"])
        self.assertEqual(total([]),0)
        self.assertAlmostEqual(percentile([20,0,10],.95),19)
