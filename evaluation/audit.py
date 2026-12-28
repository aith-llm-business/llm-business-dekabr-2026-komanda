"""Сверка опубликованных метрик, происхождения цитат и вида замечаний."""
from hashlib import sha256
import json

from .metrics import summarize
from .run import HERE, digest, read_cases, fingerprint
from .v231.archive import ENGINE, engine_hash, adapter_hash


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def verify_run(dataset, report_path, engine):
    cases = read_cases(HERE / (dataset + ".json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in cases}
    verify(report["dataset_sha256"] == digest(cases), "Изменился набор " + dataset)
    if engine == ENGINE or engine.parent.name in {"v2", "v21", "v22", "v23"}:
        expected_engine = fingerprint([engine, ENGINE.with_name("amounts.py"), ENGINE.with_name("retrieval.py")])
        expected_adapter = adapter_hash()
        from review.llm import MODELS
        verify(report["weight_sha256"] == MODELS[report["model_id"]]["sha256"], "Другие веса")
    else:
        expected_engine = sha256(engine.read_bytes()).hexdigest()
        prior = HERE / "prior"
        expected_adapter = sha256((prior / "llm.py.txt").read_bytes() + (prior / "worker.mjs.txt").read_bytes()).hexdigest()
    verify(report["engine_sha256"] == expected_engine, "Изменился движок")
    verify(report["adapter_sha256"] == expected_adapter, "Изменился адаптер")
    verify([m["id"] for m in report["methods"]] == ["baseline", "rules", "hybrid"], "Не хватает метода")
    lines = []
    for method in report["methods"]:
        rows = method["cases"]
        verify([r["id"] for r in rows] == list(by_id), "Порядок примеров изменился")
        for split in {c["split"] for c in cases}:
            sample = [r for r in rows if r["split"] == split]
            verify(method[split] == summarize(sample), "Расхождение метрик " + method["name"])
        for row in rows:
            case = by_id[row["id"]]
            verify(row["expected"] == sorted(case["expected"]) and row["split"] == case["split"],
                   "Расхождение эталона " + case["id"])
        if method["id"] == "baseline":
            continue
        found = typed = docs = quotes = references = 0
        for row in rows:
            case = by_id[row["id"]]
            data, expected = case["data"], case["expected"]
            verify(sorted(e["code"] for e in row["evidence"]) == row["predicted"], "Нет основания")
            if case["split"] != "test":
                continue
            correct = 0
            for evidence in row["evidence"]:
                quote = evidence["quote"]
                if quote:
                    verify(quote in data["contract"], "Чужая цитата " + case["id"])
                    quotes += 1
                source = evidence["source_quote"]
                if source:
                    if evidence["source"].startswith("Параметры сделки"):
                        field = {"payment": "payment_days", "acceptance": "acceptance_days",
                                 "amount": "amount"}[evidence["code"]]
                        valid = source == str(data["deal"][field])
                    else:
                        field = "policy" if evidence["source"].startswith("Регламент") else "template"
                        valid = source in data[field]
                    verify(valid, "Чужое основание " + case["id"])
                    references += 1
                code = evidence["code"]
                if code in expected:
                    found += 1
                    kind = "clarify" if code in row["clarifications"] else "deviation"
                    if expected[code]["kind"] == kind:
                        correct += 1
                        typed += 1
            if correct == len(expected) == len(row["predicted"]):
                docs += 1
        lines.append(f"{method['name']} · совпал вид у {typed}/{found} верных кодов, "
                     f"полностью по кодам и виду {docs}/{method['test']['count']}, "
                     f"сверено цитат {quotes}, оснований {references}")
    return lines


def verify_trial(result):
    from review import llm
    from .v231.source.engine import analyze
    from .compare import expected_rows
    from statistics import median

    cases = read_cases(HERE / "challenge.json")
    rows = result["cases"]
    model = result["model_id"]
    archived = fingerprint([HERE / "v2" / "engine.py.txt", ENGINE.with_name("amounts.py"),
                            ENGINE.with_name("retrieval.py")])
    previous = fingerprint([HERE / "v22/engine.py.txt", ENGINE.with_name("amounts.py"),
                            ENGINE.with_name("retrieval.py")])
    verify(result["engine_sha256"] in {archived, previous, engine_hash()}, "Неверная версия движка")
    verify(result["adapter_sha256"] == adapter_hash(), "Изменился адаптер")
    verify(result["weight_sha256"] == llm.MODELS[model]["sha256"], "Другие веса на S")
    verify(result["dataset_sha256"] == digest(cases), "Изменилась выборка S")
    verify(0 < len(rows) <= len(cases) and result["complete"] == (len(rows) == len(cases)),
           "Неверное количество договоров")
    verify(result["threads"] == 6 and result["summary"] == summarize(rows), "Неверная сводка")
    verify(result["median_ms"] == median(r["ms"] for r in rows), "Изменилась медиана")
    verify(result["peak_kib"] == max(r.get("peak_kib") or 0 for r in rows), "Изменился пик памяти")
    correct = 0
    for case, row in zip(cases, rows):
        verify(row["id"] == case["id"] and row["expected"] == sorted(case["expected"]), "Иная разметка")
        hints = row["hints"]
        verify(set(hints) <= set(llm.FIELDS) and
               all(value in case["data"]["contract"].splitlines() for value in hints.values()),
               "Подсказка отсутствует в тексте")
        expected = expected_rows(case)
        wrong = [key for key, prefix in expected.items() if row["failure"] or
                 (not hints.get(key, "").startswith(prefix) if prefix else key in hints)]
        verify(row["wrong_fields"] == wrong, "Неверная оценка выбора пункта")
        correct += len(expected) - len(wrong)
        # Первые два прогона сделаны до исправления отрицаний. Все прогнозы S
        # воспроизводим заново текущими правилами с исходными указателями.
        predictions = sorted(i["code"] for i in analyze(case["data"], hints))
        verify(row["predicted"] == predictions, "Изменился результат сверки " + case["id"])
    verify(result["correct"] == correct and result["total"] == len(rows) * len(llm.FIELDS),
           "Неверный счёт указателей")
    return f"{model} · указания {correct}/{result['total']}, завершён: {result['complete']}"


def audit():
    for name in ("golden", "challenge", "holdout"):
        file = "results.json" if name == "golden" else name + "-results.json"
        if name != "holdout":
            verify_run(name, HERE / "v1" / file, HERE / "v1" / "engine.py.txt")
        print(name)
        for line in verify_run(name, HERE / file, HERE / "prior" / "engine.py.txt"):
            print(line)


    for folder, name, engine in (
        ("v2", "blind-v2", HERE / "v2" / "engine.py.txt"),
        ("v21", "blind-v2", HERE / "v21/engine.py.txt"),
        ("v21", "fresh-v21", HERE / "v21/engine.py.txt"),
        ("v22", "blind-v2", HERE / "v22/engine.py.txt"),
        ("v22", "fresh-v21", HERE / "v22/engine.py.txt"),
        ("v22", "final-v22", HERE / "v22/engine.py.txt"),
        ("v23", "blind-v2", HERE / "v23/engine.py.txt"),
        ("v231", "blind-v2", ENGINE),
        ("v23", "fresh-v21", HERE / "v23/engine.py.txt"),
        ("v231", "fresh-v21", ENGINE),
        ("v23", "final-v22", HERE / "v23/engine.py.txt"),
        ("v231", "final-v22", ENGINE),
        ("v23", "independent-v23", HERE / "v23/engine.py.txt"),
        ("v231", "independent-v23", ENGINE),
    ):
        path = HERE / folder / (name + "-results.json")
        print(folder, name)
        for line in verify_run(name, path, engine):
            print(line)
    for path in sorted((HERE / "v2/models").glob("*-6t-16.json")):
        print(verify_trial(json.loads(path.read_bytes())))
    from .context_check import run
    saved = json.loads((HERE / "v231/context.json").read_bytes())
    verify(saved == run(archive=True), "Не воспроизвёлся поиск по длинным договорам")
    print(f"Длинные договоры · отобрано пунктов {saved['context']}/{saved['total']}")


if __name__ == "__main__":
    audit()
