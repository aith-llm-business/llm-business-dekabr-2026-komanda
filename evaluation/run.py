"""Запуск из корня проекта через python -m evaluation.run [--llm]."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from time import perf_counter

from .metrics import CODES, baseline, summarize

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden.json"
# Совместимость с проверками архивных замеров 2.3.1.
from .v231.archive import ENGINE, engine_hash
ACTIVE = HERE.parent / 'review' / 'engine.py'
ADAPTER = HERE.parent / "review" / "llm.py"
METHODS = {"baseline": "Ключевые слова", "rules": "Правила", "hybrid": "LLM и правила"}


def fingerprint(files):
    return sha256(b"".join(path.read_bytes() for path in files)).hexdigest()


def active_engine_hash():
    return fingerprint([ACTIVE, ACTIVE.with_name('amounts.py'), ACTIVE.with_name('retrieval.py'), *sorted(ACTIVE.parent.glob('consistency.py'))])


def adapter_hash():
    return fingerprint([ADAPTER, ADAPTER.with_name("worker.mjs"), ADAPTER.with_name("retrieval.py"), *sorted(ACTIVE.parent.glob("semantics.*"))])


def digest(payload):
    normalized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(normalized.encode("utf-8")).hexdigest()


def read_cases(path=GOLDEN):
    cases = json.loads(path.read_text(encoding="utf-8"))
    seen = set()
    for case in cases:
        key = case["id"]
        if key in seen or case["split"] not in ("dev", "test"):
            raise ValueError(f"{key} — проверьте раздел и уникальность идентификатора")
        seen.add(key)
        for code, label in case["expected"].items():
            if code not in CODES or label["kind"] not in ("deviation", "clarify"):
                raise ValueError(f"{key} — неизвестная метка {code}")
    return cases


def save_json(path, payload):
    """После остановки остаётся либо полный старый, либо полный новый файл."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", suffix=".tmp", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        except Exception:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def timed_call(function, *args):
    start = perf_counter()
    result = function(*args)
    return result, (perf_counter() - start) * 1000


def extract_cached(data, extract, cache, fresh):
    if not fresh and cache.exists():
        record = json.loads(cache.read_text(encoding="utf-8"))
        return record["hints"], record["ms"], True
    hints, elapsed = timed_call(extract, data)
    if not isinstance(hints, dict) or not all(isinstance(value, str) for value in hints.values()):
        raise RuntimeError("Нарушена структура ответа модели")
    save_json(cache, {"hints": hints, "ms": elapsed})
    return hints, elapsed, False


def measure(case, method, analyze, extract, cache_dir, fresh):
    data = case["data"]
    row = {
        "id": case["id"], "title": case["title"], "split": case["split"],
        "expected": sorted(case["expected"]), "failure": None,
    }
    elapsed = 0.0
    if method == "baseline":
        predicted, elapsed = timed_call(baseline, data)
    else:
        hints = None
        if method == "hybrid":
            cache = cache_dir / (digest(data) + ".json")
            start = perf_counter()
            try:
                hints, elapsed, row["reused"] = extract_cached(data, extract, cache, fresh)
            except RuntimeError as error:
                elapsed = (perf_counter() - start) * 1000
                row["failure"] = str(error)[:200] or "Сбой локальной модели"
            row["suggested"] = sorted(hints or {})
        findings, engine_ms = timed_call(analyze, data, hints)
        elapsed += engine_ms
        predicted = {finding["code"] for finding in findings}
        row["clarifications"] = sorted({
            item["code"] for item in findings if item["severity"] == "clarify"
        })
        row["evidence"] = [
            {key: item[key] for key in ("code", "location", "quote", "source", "source_quote")}
            for item in findings
        ]
    if predicted.difference(CODES):
        raise ValueError("Новый тип замечания требует явного расширения эталона")
    row["predicted"] = sorted(predicted)
    row["ms"] = round(elapsed, 6)
    return row


def benchmark(cases, include_llm=False, model_id="local", fresh=False):
    from review.engine import analyze

    extract = None
    run_info = {
        "dataset_sha256": digest(cases),
        "engine_sha256": active_engine_hash(),
        "total": len(cases),
        "splits": {s: sum(c["split"] == s for c in cases) for s in ("dev", "test")},
        "methods": [],
    }
    cache_dir = HERE / ".runs"
    if include_llm:
        from review import llm
        extract = llm.extract
        if model_id != "local":
            if model_id not in llm.MODELS:
                raise ValueError(f"Нет такой модели. Доступны {', '.join(llm.MODELS)}")
            os.environ["SVERKA_MODEL"] = model_id
        model_id = llm.active_id()
        if not llm.available():
            raise RuntimeError(f"Локальные веса {model_id} не установлены")
        # Запрещаем автоматическую замену модели на облегченную во время измерения.
        os.environ["SVERKA_MODEL"] = model_id
        threads = os.getenv("SVERKA_THREADS", "6")
        run_info.update(model_id=model_id, adapter_sha256=adapter_hash(),
                        weight_sha256=llm.MODELS[model_id]["sha256"], threads=threads)
        cache_dir /= digest([model_id, adapter_hash(), threads])
    for method, name in METHODS.items():
        if method == "hybrid" and not include_llm:
            continue
        rows = []
        for index, case in enumerate(cases, start=1):
            row = measure(case, method, analyze, extract, cache_dir, fresh)
            if method == "hybrid" and not row.get("reused") and not row["failure"]:
                row["runtime"] = llm.diagnostics()
            rows.append(row)
            if method == "hybrid":
                status = "сбой" if row["failure"] else "кэш" if row["reused"] else "готово"
                print(f"{index}/{len(cases)} {row['id']}  {status}  {row['ms']:.0f} мс", flush=True)
        result = {"id": method, "name": name}
        for split, count in run_info["splits"].items():
            if count == 0:
                continue
            result[split] = summarize([row for row in rows if row["split"] == split])
        result["cases"] = rows
        run_info["methods"].append(result)
        test = result["test"]
        print(f"{name}, test  F1={test['f1']:.3f}, FP={test['fp']}, FN={test['fn']}, "
              f"сбоев={test['failures']}", flush=True)
    run_info["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return run_info


def main():
    parser = argparse.ArgumentParser(description="Сравнить методы на эталоне договоров")
    parser.add_argument("--llm", action="store_true", help="Добавить гибрид с локальной моделью")
    parser.add_argument("--fresh", action="store_true", help="Выполнить все вызовы модели заново")
    parser.add_argument("--model-id", default="local", help="Модель, квантизация и конфигурация")
    parser.add_argument("--output", type=Path, help="Сохранить отчёт по указанному пути")
    sets = parser.add_mutually_exclusive_group()
    sets.add_argument("--holdout", action="store_true", help="Дополнительная отложенная выборка")
    sets.add_argument("--challenge", action="store_true", help="Отдельный стресс-тест перефразировок")
    sets.add_argument("--blind", action="store_true", help="Новые договоры версии 2.0")
    sets.add_argument("--control", action="store_true", help="Независимые договоры версии 2.1")
    sets.add_argument("--final", action="store_true", help="Контрольный набор версии 2.2")
    sets.add_argument("--independent", action="store_true", help="Новые договоры версии 2.3")
    args = parser.parse_args()
    dataset = next((name for selected, name in (
        (args.independent, "independent-v23"), (args.final, "final-v22"), (args.control, "fresh-v21"), (args.blind, "blind-v2"),
        (args.challenge, "challenge"), (args.holdout, "holdout"),
    ) if selected), "golden")
    filename = "results.json" if dataset == "golden" else dataset + "-results.json"
    output = args.output or HERE / ".runs" / "repeats" / (filename if args.llm else dataset + "-rules.json")
    cases = read_cases(HERE / (dataset + ".json"))
    report = benchmark(cases, args.llm, args.model_id, args.fresh)
    save_json(output, report)
    print(f"Отчёт записан в {output}")


if __name__ == "__main__":
    main()
