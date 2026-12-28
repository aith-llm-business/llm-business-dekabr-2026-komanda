"""Проверки эталонной выборки, подсчёта метрик и регистрации отказов модели."""

import json

import pytest

from evaluation.metrics import CODES, confusion, summarize
from evaluation.run import digest, extract_cached, measure, read_cases, save_json
from review.engine import analyze


def test_golden_set_has_separate_splits_and_evidence():
    cases = read_cases()
    assert len({digest(case["data"]) for case in cases}) == len(cases)
    split_contracts = {}
    for split in ("dev", "test"):
        members = [case for case in cases if case["split"] == split]
        assert any(not case["expected"] for case in members)
        assert {k for case in members for k in case["expected"]} == set(CODES)
        split_contracts[split] = {case["data"]["contract"] for case in members}
        for case in members:
            for label in case["expected"].values():
                assert all(label[key].strip() for key in ("source", "location", "reason"))
    assert split_contracts["dev"].isdisjoint(split_contracts["test"])


def test_development_examples_include_expected_kind():
    for case in read_cases():
        if case["split"] != "dev":
            continue
        expected = {key: label["kind"] for key, label in case["expected"].items()}
        observed = {
            f["code"]: "clarify" if f["severity"] == "clarify" else "deviation"
            for f in analyze(case["data"])
        }
        assert observed == expected, case["id"]


def test_micro_scores_count_pairs_instead_of_averaging_documents():
    scores = confusion(
        [{"act", "amount", "payment"}, {"payment"}, set()],
        [{"act", "payment"}, set(), {"amount"}],
        CODES,
    )
    assert (scores["tp"], scores["fp"], scores["fn"], scores["tn"]) == (2, 1, 2, 13)
    assert scores["precision"] == pytest.approx(2 / 3)
    assert scores["recall"] == pytest.approx(0.5)
    assert scores["f1"] == pytest.approx(4 / 7)


def test_empty_labels_and_predictions_do_not_inflate_f1():
    scores = confusion([set()], [set()], CODES)
    assert scores["tn"] == 6
    assert scores["precision"] == scores["recall"] == scores["f1"] == 0


def test_document_metrics_and_error_breakdown():
    rows = [
        {"id": f"x{i}", "title": "Пример", "expected": [], "predicted": [], "ms": i}
        for i in range(1, 21)
    ]
    rows[-1].update(expected=["payment"], predicted=["amount"])
    result = summarize(rows)
    assert result["count"] == 20
    assert result["exact_match"] == 19 / 20
    assert result["p95_ms"] == 19
    assert result["mean_ms"] == 10.5
    assert result["by_code"]["payment"]["fn"] == 1
    assert result["by_code"]["amount"]["fp"] == 1
    assert result["errors"][0]["missed"] == ["payment"]
    assert result["errors"][0]["extra"] == ["amount"]


def test_hybrid_fallback_is_counted_even_if_rules_are_correct(tmp_path):
    def offline(_):
        raise RuntimeError("Модель недоступна")

    case = next(c for c in read_cases() if c["split"] == "dev" and not c["expected"])
    row = measure(case, "hybrid", analyze, offline, tmp_path, fresh=True)
    result = summarize([row])
    assert result["failures"] == 1 and result["exact_match"] == 1
    assert result["errors"][0]["failure"] == "Модель недоступна"
    assert not list(tmp_path.iterdir())


def test_cached_extraction_keeps_original_latency_and_fresh_runs_again(tmp_path):
    cache = tmp_path / "run.json"
    calls = []

    def extract(data):
        calls.append(data)
        return {"act": "Акт составляется сторонами."}

    hints, elapsed, reused = extract_cached({}, extract, cache, fresh=False)
    assert not reused
    assert extract_cached({}, extract, cache, fresh=False) == (hints, elapsed, True)
    assert len(calls) == 1
    assert not extract_cached({}, extract, cache, fresh=True)[2]
    assert len(calls) == 2


def test_invalid_result_keeps_previous_report(tmp_path):
    path = tmp_path / "result.json"
    save_json(path, {"f1": 0.6})
    with pytest.raises(ValueError):
        save_json(path, {"f1": float("nan")})
    assert json.loads(path.read_text(encoding="utf-8")) == {"f1": 0.6}
    assert list(tmp_path.iterdir()) == [path]
