"""Локальная оценка поиска, цитат и поведения помощника по зафиксированной разметке."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from evaluation.run import fingerprint, save_json
from review import assistant, retrieval, semantics, server

HERE = Path(__file__).parent
CORPUS = HERE / "evidence_cases.json"
LOCK = "3ec9927d266e58d2c45fdee147196edadaf272e03445c5559900df520c99a196"
SOURCE_KEYS = {label: key for key, label in retrieval.LABELS.items()}
# Отчёт и поиск по-разному называют одно поле суммы в карточке сделки.
DEAL_LABELS = {"стоимость услуг, ₽": "общая стоимость услуг, ₽"}


def load_corpus():
    raw = CORPUS.read_bytes()
    if sha256(raw).hexdigest() != LOCK:
        raise ValueError("Разметка контрольных фрагментов изменилась.")
    return json.loads(raw)


def audit_search(corpus, indexes, neural=False):
    results = []
    for pack, index in indexes.items():
        cases = [case for case in corpus["retrieval"] if case["pack"] == pack]
        queries = [case["query"] for case in cases]
        rankings = index.search_many(queries, 5) if neural else [index.search(q, 5) for q in queries]
        available = {(source, row.location, row.text) for source, rows in index.rows.items() for row in rows}
        for case, hits in zip(cases, rankings):
            gold = {tuple(ref) for ref in case["gold"]}
            if not gold <= available:
                raise ValueError(f"{case['id']}: проверьте точную разметку и редакцию.")
            ranked = [(row.source, row.location, row.text) for row in hits]
            ranks = [rank for rank, ref in enumerate(ranked, 1) if ref in gold]
            results.append(dict(id=case["id"], pack=pack, ranks=ranks, ranks_total=len(ranked),
                                active_only=all(ref in available for ref in ranked),
                                expected=len(gold), ranked=ranked,
                                neural_batch=index.neural_used if neural else False))
    expected = sum(row["expected"] for row in results)
    ranked = sum(row["ranks_total"] for row in results)
    matches = sum(len(row["ranks"]) for row in results)
    return dict(
        questions=len(results), anchors=expected, returned=ranked, matched=matches,
        hit_1=sum(1 in row["ranks"] for row in results), hit_5=sum(bool(row["ranks"]) for row in results),
        all_5=sum(len(row["ranks"]) == row["expected"] for row in results),
        precision_5=round(matches / ranked, 6) if ranked else None,
        recall_5=round(matches / expected, 6),
        queries_with_inactive_hits=sum(not row["active_only"] for row in results), results=results,
    )


def audit_findings(corpus, indexes, reports):
    results = []
    missed = []
    for pack, report in reports.items():
        expected = corpus["findings"][pack]
        seen = set()
        index = indexes[pack]
        for item in report["findings"]:
            code = item["code"]
            seen.add(code)
            source, _, location = item["source"].partition(" · ")
            key = SOURCE_KEYS.get(source)
            quote = item["source_quote"]
            label = location.casefold()
            if key == "deal":
                label = DEAL_LABELS.get(label, label)
            valid_basis = bool(quote and any(
                row.text == quote and row.location.casefold() == label
                for row in index.rows.get(key, [])
            ))
            contract = item["location"] if item["quote"] else None
            valid_contract = contract is None or any(
                row.location == contract and row.text == item["quote"] for row in index.rows["contract"]
            )
            target = expected.get(code)
            exact = bool(target and contract in target["contract"] and
                         key == target["source"] and quote == target["quote"])
            results.append(dict(pack=pack, code=code, severity=item["severity"],
                                valid_basis=valid_basis, valid_contract=valid_contract,
                                expected=target is not None, correct_pair=exact and valid_basis and valid_contract,
                                basis=[key, location, quote], evidence=[contract, item["quote"]]))
        missed.extend([pack, code] for code in sorted(expected.keys() - seen))
    total = sum(len(row) for row in corpus["findings"].values())
    return dict(expected=total, produced=len(results),
                valid_basis=sum(row["valid_basis"] for row in results),
                valid_contract=sum(row["valid_contract"] for row in results),
                correct_pair=sum(row["correct_pair"] for row in results),
                unexpected=sum(not row["expected"] for row in results), missing=missed, results=results)


def audit_assistant(corpus, reports):
    results = []
    for case in corpus["questions"]:
        stub = case.get("stub")
        observed = []

        def explain(question, context):
            index = next((row["id"] for row in context if row["source"] == "Договор"
                          and row["location"] == stub["cite"]), 0)
            observed.append(index)
            return dict(source=index, answer=stub["answer"])

        with patch.object(assistant.llm, "available", return_value=stub is not None), \
                patch.object(assistant.llm, "explain", side_effect=explain):
            result = assistant.answer(reports[case["pack"]], case["question"])
        expect = case["expect"]
        method = result["method"]
        gold = set(case.get("gold_locations", []))
        recovered = {row["location"] for row in result["sources"] if row["source"] == "Договор"}
        recovered &= gold
        if expect == "refusal":
            passed = method == "search" and assistant.MISSING in result["answer"]
        elif expect == "retrieval":
            passed = method == "search" and recovered == gold
        else:
            passed = method == expect and recovered == gold
        if stub:
            passed = passed and bool(observed and observed[0])
        results.append(dict(id=case["id"], pack=case["pack"], mode="stub" if stub else "no_generator",
                            expected=expect, method=method, passed=passed, received_citation=observed,
                            recovered_locations=sorted(recovered), result=result))
    by_mode = Counter(row["mode"] for row in results)
    return dict(total=len(results), modes=dict(by_mode), passed=sum(row["passed"] for row in results),
                failed=[row["id"] for row in results if not row["passed"]], results=results)


def run(neural=False):
    corpus = load_corpus()
    indexes = {pack: retrieval.Retriever(inputs) for pack, inputs in corpus["packs"].items()}
    search = {"lexical": audit_search(corpus, indexes)}
    if neural:
        search["mini_lm"] = audit_search(corpus, indexes, neural=True)
    with patch.object(semantics, "available", return_value=False):
        reports = {pack: server._new_report(dict(inputs=inputs, mode="rules"))
                   for pack, inputs in corpus["packs"].items()}
        found = audit_findings(corpus, indexes, reports)
        helper = audit_assistant(corpus, reports)
    source = Path(server.__file__).parent
    bounds = ("assistant.py", "retrieval.py", "semantics.py", "engine.py", "amounts.py", "scope.py", "server.py")
    return dict(
        corpus_sha256=LOCK, code_sha256=fingerprint([source / name for name in bounds]),
        generated_at=datetime.now(timezone.utc).isoformat(),
        search=search, findings=found, assistant=helper,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mini-lm", action="store_true", help="Добавить локальный прогон энкодера MiniLM.")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Укажите новый файл, чтобы сохранить предыдущий прогон.")
    report = run(neural=args.mini_lm)
    save_json(args.out, report)
    summary = {key: {k: v for k, v in report[key].items() if k != "results"} for key in ("findings", "assistant")}
    summary["search"] = {key: {k: v for k, v in row.items() if k != "results"} for key, row in report["search"].items()}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
