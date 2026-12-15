"""Регрессионные проверки сборки контекста и расчёта метрик."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from context_retrieval import load_corpus, retrieve
from context_retrieval.evaluate import DATA, evaluate, load_cases


def _source(source_id, text, *, active=True, source_kind="regulation"):
    return {
        "id": source_id,
        "doc_id": source_id.split("-")[0],
        "source_kind": source_kind,
        "title": f"Источник {source_id}",
        "section": "2.1",
        "version": "2" if active else "1",
        "active": active,
        "text": text,
    }


PAYMENT = _source("REG-2", "Оплата услуг. Срок оплаты составляет 30 календарных дней.")
ACT = _source("TPL-2", "Акт приёмки подписывается обеими сторонами.", source_kind="template")
OTHER = _source("REG-3", "Передача исключительных прав согласуется отдельно.")
ARCHIVED = _source("ARC-1", "Оплата услуг. Срок оплаты составляет 90 календарных дней.", active=False)


def _case(case_id, query, *relevant, status="ok", category="typical"):
    return {
        "id": case_id,
        "category": category,
        "query": query,
        "expected_status": status,
        "relevant_ids": list(relevant),
        "criterion": "Вернуть указанные фрагменты с ожидаемым статусом.",
    }


def _output(status, fragments):
    return {"status": status, "reason": "Результат тестовой выдачи.", "fragments": fragments}


class RetrievalTests(unittest.TestCase):
    def test_selects_current_source_and_preserves_citation(self):
        fragments = [ARCHIVED, PAYMENT, OTHER]
        result = retrieve("Каков срок оплаты услуг?", fragments, k=1)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["fragments"]), 1)
        fragment = result["fragments"][0]
        self.assertEqual({key: fragment[key] for key in PAYMENT}, PAYMENT)

    def test_empty_request_needs_clarification(self):
        result = retrieve(" \n ", [PAYMENT, ACT])
        self.assertEqual(result["status"], "clarification")
        self.assertEqual(result["fragments"], [])

    def test_absent_subject_does_not_return_unrelated_text(self):
        result = retrieve("Как начисляется курортный сбор?", [PAYMENT, ACT, OTHER])
        self.assertEqual(result["status"], "no_results")
        self.assertEqual(result["fragments"], [])

    def test_respects_limit_and_output_is_deterministic(self):
        fragments = [PAYMENT, ACT, OTHER, ARCHIVED]
        result = retrieve("Уточните оплату услуг и акт приёмки", fragments, k=1)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result, retrieve("Уточните оплату услуг и акт приёмки", fragments, k=1))
        self.assertEqual(len(result["fragments"]), 1)


class EvaluationTests(unittest.TestCase):
    def test_metrics_distinguish_partial_extra_and_abstained(self):
        cases = [
            _case("A", "Срок оплаты и акт", "REG-2", "TPL-2", category="hard"),
            _case("B", "Срок оплаты", "REG-2"),
            _case("C", "Курортный сбор", status="no_results", category="edge"),
            _case("D", "", status="clarification", category="edge"),
        ]
        outputs = [
            _output("ok", [PAYMENT]),
            _output("ok", [PAYMENT, OTHER]),
            _output("no_results", []),
            _output("no_results", []),
        ]
        with patch("context_retrieval.evaluate.retrieve", side_effect=outputs):
            report = evaluate([PAYMENT, ACT, OTHER], cases, k=3)

        summary = report["summary"]
        self.assertEqual(summary["macro_recall_at_k"], 0.75)
        self.assertEqual(summary["macro_precision_at_k"], 0.75)
        self.assertEqual(summary["status_rate"], {"passed": 3, "total": 4, "value": 0.75})
        self.assertEqual(summary["complete_context_rate"], {"passed": 1, "total": 2, "value": 0.5})
        self.assertEqual(summary["exact_case_rate"], {"passed": 1, "total": 4, "value": 0.25})
        self.assertEqual(summary["safe_abstention_rate"], {"passed": 1, "total": 2, "value": 0.5})
        self.assertEqual(report["cases"][0]["missing_ids"], ["TPL-2"])
        self.assertEqual(report["cases"][1]["extra_ids"], ["REG-3"])
        self.assertIsNone(report["by_category"]["edge"]["macro_recall_at_k"])

    def test_invalid_or_duplicate_citations_fail_exact_context(self):
        case = _case("A", "Срок оплаты", "REG-2")
        wrong = dict(PAYMENT, text="Пункт содержит сумму, которой нет в источнике.")
        unknown = _source("UNKNOWN-1", "Пункт отсутствует в корпусе.")
        with patch(
            "context_retrieval.evaluate.retrieve",
            return_value=_output("ok", [wrong, PAYMENT, ARCHIVED, unknown]),
        ):
            report = evaluate([PAYMENT, ARCHIVED], [case], k=3)
        row = report["cases"][0]
        self.assertFalse(row["passed"])
        self.assertFalse(row["citations_ok"])
        self.assertFalse(row["complete_context"])
        self.assertEqual(len(row["citation_errors"]), 5)

    def test_case_loader_rejects_archived_or_missing_gold(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.json"
            for source_id in ("ARC-1", "MISSING"):
                with self.subTest(source_id=source_id):
                    example = _case("A", "Срок оплаты", source_id)
                    path.write_text(json.dumps({"cases": [example]}), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "действующие"):
                        load_cases(path, [PAYMENT, ARCHIVED])

    def test_bundled_cases_have_all_categories_and_checkable_sources(self):
        fragments = load_corpus(DATA / "corpus.json")
        cases = load_cases(DATA / "cases.json", fragments)
        self.assertEqual({case["category"] for case in cases}, {"typical", "hard", "edge"})
        self.assertEqual(
            {case["expected_status"] for case in cases},
            {"ok", "no_results", "clarification"},
        )
        self.assertTrue(any(len(case["relevant_ids"]) >= 2 for case in cases))
        report = evaluate(fragments, cases)
        self.assertEqual(report["summary"]["cases"], len(cases))
        self.assertEqual(report["summary"]["citations_rate"]["passed"], len(cases))


if __name__ == "__main__":
    unittest.main()
