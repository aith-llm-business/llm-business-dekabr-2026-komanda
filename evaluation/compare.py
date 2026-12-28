"""Сравнение локальных моделей на одинаковых 16 договорах, без кэша и внешних API."""
import argparse
from datetime import datetime, timezone
import os
from statistics import median
from pathlib import Path
from time import perf_counter

from review import llm
from review.engine import analyze
from .run import read_cases, HERE, save_json, digest, active_engine_hash as engine_hash, adapter_hash
from .metrics import summarize


def expected_rows(case):
    """Ручной ключ именно к S01…S16. Никаких сведений о разметке на входе модели."""
    positions = dict(amount="2.1.", payment="2.2.", price_change="2.3.", acceptance="3.1.",
                     act="3.2.", confidentiality="4.1.")
    if case["id"] in {"S13", "S14"}:
        positions["act"] = None  # инвентаризация и дефекты, не приёмка
    if case["id"] == "S04":
        positions["amount"] = None  # указан бюджет этапа без общей цены
    return positions


def compare(model_id, threads=6, limit=16):
    if model_id not in llm.MODELS or not llm.installed(model_id):
        raise ValueError(f"Установите {model_id} до начала измерения")
    os.environ["SVERKA_MODEL"] = model_id
    os.environ["SVERKA_THREADS"] = str(threads)
    cases = read_cases(HERE / "challenge.json")[:limit]
    rows = []
    llm.close()
    try:
        for case in cases:
            failure, hints = None, {}
            start = perf_counter()
            try:
                hints = llm.extract(case["data"])
            except RuntimeError as err:
                failure = str(err)
            items = analyze(case["data"], hints)
            elapsed = (perf_counter()-start)*1000
            keys = expected_rows(case)
            misses = [key for key, prefix in keys.items() if failure or
                      (not hints.get(key, "").startswith(prefix) if prefix else key in hints)]
            rows.append(dict(id=case["id"], title=case["title"], expected=sorted(case["expected"]),
                             predicted=sorted(item["code"] for item in items),
                             failure=failure, hints=hints, wrong_fields=misses,
                             ms=round(elapsed, 2), **llm.diagnostics()))
            print(model_id, case["id"], round(elapsed), "мс", misses, failure or "", flush=True)
            # Не держим компьютер занятым при отказах или устойчивой задержке.
            # Такие замеры помечаются как незавершённые и не участвуют в выборе.
            if len(rows) >= 2 and all(r["failure"] for r in rows[-2:]):
                break
            if len(rows) >= 3 and min(r["ms"] for r in rows[-3:]) > 45000:
                break
    finally:
        llm.close()
    correct = sum(len(llm.FIELDS)-len(r["wrong_fields"]) for r in rows)
    return dict(model_id=model_id, threads=threads, summary=summarize(rows), correct=correct,
                total=len(rows)*len(llm.FIELDS), complete=len(rows) == len(cases),
                peak_kib=max((r.get("peak_kib") or 0) for r in rows),
                median_ms=median(r["ms"] for r in rows), generated_at=datetime.now(timezone.utc).isoformat(),
                dataset_sha256=digest(cases), engine_sha256=engine_hash(), adapter_sha256=adapter_hash(),
                weight_sha256=llm.MODELS[model_id]["sha256"], cases=rows)


def main():
    parser = argparse.ArgumentParser(description="Сравнить локальные веса на S без повторного использования ответов")
    parser.add_argument("models", nargs="+", choices=list(llm.MODELS))
    parser.add_argument("--threads", type=int, default=6, choices=range(1,11))
    parser.add_argument("--limit", type=int, default=16, choices=range(1,17))
    parser.add_argument("--output-dir", type=Path, default=HERE / "v2" / "models",
                        help="Отдельная папка для повторных прогонов")
    args = parser.parse_args()
    for model in args.models:
        report = compare(model, args.threads, args.limit)
        name = f"{model}-{args.threads}t-{args.limit}.json"
        save_json(args.output_dir / name, report)
        print(name, report["correct"], report["total"], "F1", report["summary"]["f1"], flush=True)


if __name__ == "__main__":
    main()
