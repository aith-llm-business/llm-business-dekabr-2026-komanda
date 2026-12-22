"""Воспроизводимый замер сборки контекста по эталонной разметке."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

from . import load_corpus, retrieve

DATA = Path(__file__).resolve().parents[1] / "data"
CATEGORIES = ("typical", "hard", "edge")
STATUSES = ("ok", "no_results", "clarification")


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def load_cases(path, fragments):
    """Проверить, что каждый случай содержит проверяемые ожидания."""
    document = _read_json(path)
    cases = document.get("cases") if isinstance(document, dict) else None
    if not isinstance(cases, list) or not cases:
        raise ValueError("В наборе должен быть непустой список cases.")

    active_ids = {fragment["id"] for fragment in fragments if fragment["active"]}
    seen = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Каждый элемент cases должен быть объектом.")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id.strip() or case_id in seen:
            raise ValueError(f"Недопустимый или повторный идентификатор случая {case_id!r}.")
        seen.add(case_id)
        if case.get("category") not in CATEGORIES or case.get("expected_status") not in STATUSES:
            raise ValueError(f"Случай {case_id}: неизвестная категория или статус.")
        if not isinstance(case.get("query"), str):
            raise ValueError(f"Случай {case_id}: нужен текст запроса.")
        if not isinstance(case.get("criterion"), str) or not case["criterion"].strip():
            raise ValueError(f"Случай {case_id}: укажите условие прохождения.")
        relevant = case.get("relevant_ids")
        if not isinstance(relevant, list) or not all(isinstance(item, str) for item in relevant):
            raise ValueError(f"Случай {case_id}: relevant_ids должен быть списком идентификаторов.")
        if len(relevant) != len(set(relevant)):
            raise ValueError(f"Случай {case_id}: идентификаторы в эталоне повторяются.")
        if not set(relevant) <= active_ids:
            raise ValueError(f"Случай {case_id}: эталон должен ссылаться на действующие фрагменты.")
        if bool(relevant) != (case["expected_status"] == "ok"):
            raise ValueError(f"Случай {case_id}: эталон фрагментов не соответствует статусу.")
    return cases


def _fingerprint(entries):
    data = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _case_result(case, result, originals, k):
    selected = result["fragments"]
    returned = [fragment["id"] for fragment in selected]
    gold = case["relevant_ids"]
    top_k = returned[:k]
    matched = set(top_k).intersection(gold)
    missing = [item for item in gold if item not in matched]
    extra = [item for item in returned if item not in gold]
    status_ok = result["status"] == case["expected_status"]
    citation_errors = []
    for fragment in selected:
        source_id = fragment["id"]
        original = originals.get(source_id)
        if original is None:
            citation_errors.append(f"{source_id}: отсутствует в корпусе")
        elif not original["active"]:
            citation_errors.append(f"{source_id}: источник не действует")
        elif any(key not in fragment or fragment[key] != value for key, value in original.items()):
            citation_errors.append(f"{source_id}: текст или метаданные не совпадают с источником")
    if len(returned) != len(set(returned)):
        citation_errors.append("Идентификаторы фрагментов повторяются")
    if len(returned) > k:
        citation_errors.append("Число возвращённых фрагментов превышает K")
    citations_ok = not citation_errors
    complete = bool(gold) and status_ok and citations_ok and not missing
    exact = status_ok and citations_ok and not missing and not extra
    # Для воздержаний полнота и точность контекста не определены.
    recall = precision = None
    if gold:
        recall = len(matched) / len(gold)
        precision = len(matched) / len(top_k) if top_k else 0.0
    return {
        "id": case["id"],
        "category": case["category"],
        "query": case["query"],
        "criterion": case["criterion"],
        "expected_status": case["expected_status"],
        "status": result["status"],
        "reason": result["reason"],
        "relevant_ids": gold,
        "returned_ids": returned,
        "missing_ids": missing,
        "extra_ids": extra,
        "recall_at_k": recall,
        "precision_at_k": precision,
        "status_ok": status_ok,
        "citations_ok": citations_ok,
        "citation_errors": citation_errors,
        "complete_context": complete if gold else None,
        "safe_abstention": exact if not gold else None,
        "passed": exact,
    }


def _fraction(values):
    values = [value for value in values if value is not None]
    passed = sum(values)
    return {
        "passed": passed,
        "total": len(values),
        "value": round(passed / len(values), 6) if values else None,
    }


def _macro(values):
    sample = [item for item in values if item is not None]
    return round(mean(sample), 6) if sample else None


def _summarize(rows):
    return {
        "cases": len(rows),
        "macro_recall_at_k": _macro(row["recall_at_k"] for row in rows),
        "macro_precision_at_k": _macro(row["precision_at_k"] for row in rows),
        "status_rate": _fraction(row["status_ok"] for row in rows),
        "complete_context_rate": _fraction(row["complete_context"] for row in rows),
        "exact_case_rate": _fraction(row["passed"] for row in rows),
        "safe_abstention_rate": _fraction(row["safe_abstention"] for row in rows),
        "citations_rate": _fraction(row["citations_ok"] for row in rows),
    }


def evaluate(fragments, cases, k=5):
    """Замерить выдачу и статус каждого запроса, затем собрать показатели."""
    if type(k) is not int or k < 1:
        raise ValueError("K должно быть положительным целым числом.")
    originals = {fragment["id"]: fragment for fragment in fragments}
    rows = [
        _case_result(case, retrieve(case["query"], fragments, k=k), originals, k)
        for case in cases
    ]
    return {
        "schema_version": 1,
        "k": k,
        "corpus_sha256": _fingerprint(fragments),
        "cases_sha256": _fingerprint(cases),
        "summary": _summarize(rows),
        "by_category": {
            name: _summarize([row for row in rows if row["category"] == name])
            for name in CATEGORIES
        },
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DATA / "corpus.json")
    parser.add_argument("--cases", type=Path, default=DATA / "cases.json")
    parser.add_argument("--k", type=int, default=5)
    files = parser.add_mutually_exclusive_group()
    files.add_argument("--output", type=Path, help="Сохранить полный замер в JSON.")
    files.add_argument("--check", type=Path, help="Сравнить замер с сохранённым JSON.")
    args = parser.parse_args()
    try:
        fragments = load_corpus(args.corpus)
        cases = load_cases(args.cases, fragments)
        computed = evaluate(fragments, cases, args.k)
        if args.check is not None:
            pinned = _read_json(args.check)
            if pinned != computed:
                parser.exit(1, f"Замер отличается от сохранённого файла {args.check}.\n")
            print(f"Замер совпадает с файлом {args.check}. Случаев: {len(cases)}.")
        else:
            report = json.dumps(computed, ensure_ascii=False, indent=2) + "\n"
            if args.output is None:
                print(report, end="")
            else:
                args.output.write_text(report, encoding="utf-8", newline="\n")
                print(f"Замер сохранён в {args.output}. Случаев: {len(cases)}.")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

