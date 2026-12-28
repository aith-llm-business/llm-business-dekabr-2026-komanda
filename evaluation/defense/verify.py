"""Сверка артефактов защиты. Работает без сети, весов, базы и ключей."""
from decimal import Decimal
import os

from evaluation.defense import score
from evaluation.stage9.current import statistics


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_local(model_id, file_name, report):
    log = score.load(file_name)
    config = log["configuration"]
    cases = score.read_cases(score.BASE.parent / "series_z/first-pass.json")
    evidence = score.load("../series_z/evidence.json")
    require(log["complete"] and log["total"] == len(cases), "Неполный прогон")
    require(config["file_sha256"] == score.Z_HASH and config["dataset_sha256"] == score.digest(cases),
            "Набор не совпадает с серией Z")
    require(config["source_files"] == list(score.SOURCE)
            and config["code_sha256"] == report["release_sha256"], "Другая версия кода")
    require(config["model_sha256"] == {model_id: score.llm.MODELS[model_id]["sha256"]},
            "Другая версия весов")
    require([m["id"] for m in log["methods"]] == ["baseline", "rules", model_id], "Неверные методы")
    for item in log["methods"]:
        key, rows = item["id"], item["cases"]
        mode = "llm" if key == model_id else key
        require([r["id"] for r in rows] == [c["id"] for c in cases], "Нарушен состав серии")
        require(item["test"] == statistics(rows, cases, mode), "Не совпала статистика")
    result = log["methods"][-1]
    require(all(r["mode"] == "llm" and r["runtime"].get("model_id") == model_id
                and not r["failure"] for r in result["cases"]), "Сработал резервный режим")
    require([r["id"] for r in result["repeats"]] == ["Z01", "Z06", "Z10"], "Проверьте повторы")
    measures = score.details(cases, evidence, model_id, result["cases"], result["repeats"])
    print(model_id, {k: measures[k] for k in (
        "tp", "fp", "fn", "exact", "typed", "grounded", "stable", "p50_ms", "p95_ms", "pointers")})
    return measures


def main():
    report = score.calculate()
    require(report == score.load("metrics.json"), "Сводка и контрольный расчёт расходятся")
    require(score.combined("z") == score.load("combined-z.json"), "Проверьте объединение журналов Z")
    bill = report["billing"]
    count = sum(j["requests"] for j in bill["journals"].values())
    require(count == 108 and Decimal(bill["total_usd"]) == Decimal("0.0137944371") - Decimal("0.005420770"),
            "Расход не совпал с зафиксированным изменением баланса")
    print("Сверены первые прогоны, повторы и расходы.", count, "запросов,", bill["total_usd"], "USD.")
    cases = score.read_cases(score.BASE.parent / "series_x/first-pass.json")
    rows = [score.measure(case, "rules") for case in cases]
    checks = statistics(rows, cases, "rules")
    print("Правила на X", {k: checks[k] for k in ("tp", "fp", "fn", "typed_exact")})
    for model, path in [(score.llm.LIGHT, "confirmed-z-1.7b.json"), (score.llm.DEFAULT, "confirmed-z-4b.json")]:
        check_local(model, path, report)


if __name__ == "__main__":
    os.environ.pop("DISPUTA_API_KEY", None)
    main()
