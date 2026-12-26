import csv
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from benchmark import ROOT, cases, load_corpus, normalize_usage, run_case
from report import model, percentile, plot, render, summarize, total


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


class PublishedExperiment(TestCase):
    @classmethod
    def setUpClass(cls):
        ids = [row["id"] for row in cases()]
        cls.cloud = [summarize(ROOT / "runs" / f"json-{name}.jsonl", ids)
                     for name in ("micro", "oss")]
        cls.params = model(cls.cloud, json.loads((ROOT / "assumptions.json").read_text("utf-8")))

    def test_usage_matches_disputa(self):
        billing = json.loads((ROOT / "runs" / "billing.json").read_text("utf-8"))
        paid = Decimal(0)
        for item in billing["models"]:
            suffix = "micro" if item["model"] == "amazon/nova-micro-v1" else "oss"
            calls = []
            for series in ("probe", "disputa", "json"):
                path = ROOT / "runs" / f"{series}-{suffix}.jsonl"
                meta, *rows = [json.loads(s, parse_float=Decimal) for s in path.read_text("utf-8").splitlines()]
                self.assertEqual(meta["model"], item["model"])
                calls.extend(a for row in rows for a in row["attempts"])
            self.assertEqual(len(calls), item["calls"])
            for key, field in (("input", "tokensIn"), ("output", "tokensOut"), ("cached_input", "tokensCached")):
                self.assertEqual(sum(a[key] for a in calls), item[field])
            subtotal = sum(a["provider_cost_usd"] for a in calls)
            self.assertEqual(round(subtotal, 6), Decimal(str(item["cost"])))
            paid += subtotal
        self.assertAlmostEqual(float(paid), billing["spent_usd"], places=12)

    def test_cost_includes_unsolved_cases(self):
        micro, oss = self.cloud
        self.assertEqual([micro["solved"], oss["solved"]], [36, 38])
        self.assertAlmostEqual(micro["unit"], 0.000517335 / 36, places=12)
        self.assertAlmostEqual(oss["unit"], 0.001725480 / 38, places=12)
        summary = render(self.cloud, [], self.params)
        self.assertIn("0.002242815", summary)
        self.assertIn("0.008622250", summary)
        self.assertIn("0.027244421", summary)

    def test_capacity_and_extrapolation_are_separate(self):
        p = self.params
        self.assertEqual(p["cap"], 22934)
        self.assertIsNone(p["crossing"][0])
        self.assertGreater(p["crossing"][1], p["cap"])
        with TemporaryDirectory() as output:
            plot(Path(output), self.cloud, p)
            with (Path(output) / "cost.csv").open(newline="", encoding="utf-8") as f:
                rows = {int(r["solved_per_month"]): r for r in csv.DictReader(f)}
        for n in (120, 600, p["cap"]):
            self.assertAlmostEqual(float(rows[n]["own_server_usd"]), p["fixed"] + n * p["variable"])
        for n, row in rows.items():
            if n > p["cap"]:
                self.assertEqual(row["own_server_usd"], "")
        near = rows[round(p["crossing"][1])]
        self.assertAlmostEqual(float(near["extrapolation_only_usd"]), float(near["openai/gpt-oss-20b"]), delta=0.00001)
