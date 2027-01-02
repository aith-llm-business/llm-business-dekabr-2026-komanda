"""Регрессия 1.3. Локальный запуск из корня проекта через python -m tools.measure_13."""
import json
import os
from statistics import median
from time import perf_counter
from unittest.mock import patch

from evaluation.classification import evaluate
from review.server import _new_report
from review.validation import DEFAULT_OPTIONS
from review.version import VERSION


def benchmarks():
    """Проверяем одинаковые эталоны со старым запросом и с настройками интерфейса."""
    predict = evaluate.predict

    def with_options(data):
        return predict({**data, "options": DEFAULT_OPTIONS.copy()})

    with patch.object(evaluate, "predict", with_options):
        current = {"known": evaluate.known(), "fresh": evaluate.fresh()[1]}
    previous = {"known": evaluate.known(), "fresh": evaluate.fresh()[1]}
    return {"without_options": previous, "with_options": current}


def long_document():
    start = "2.1. Общая стоимость услуг 5 000 рублей.\n"
    end = ("\n── Вложение 1 ──\nПриложение № 1\n90.2. Стоимость услуг 1000 рублей.\n"
           "90.3. Договор автоматически продлевается.")
    filler = "Исполнитель предоставляет заказчику инструкции по установке программного обеспечения.\n"
    text = start + (filler * 6000)[:500_000-len(start)-len(end)] + end
    if len(text) != 500_000:
        raise ValueError("Неверная длина контрольного документа.")
    samples = []
    for _ in range(3):
        data = {"contract": text, "options": DEFAULT_OPTIONS.copy()}
        started = perf_counter()
        report = _new_report({"inputs": data, "mode": "rules"})
        samples.append(round(perf_counter() - started, 3))
        rows = {item["code"]: item for item in report["findings"]}
        if not (rows["conflict_amount"]["quote"].startswith("90.2.")
                and rows["conflict_amount"]["source_quote"] == start.strip()
                and rows["risk_renewal"]["quote"].startswith("90.3.")):
            raise ValueError("Не обнаружены контрольные условия в конце текста.")
    return {"chars": len(text), "seconds": samples, "median": median(samples),
            "codes": sorted(rows), "legal_rules": report["law"]["size"]}


if __name__ == "__main__":
    os.environ["SVERKA_ENCODER"] = "off"
    print(json.dumps({"version": VERSION, "options": DEFAULT_OPTIONS, **benchmarks(),
                      "long_document": long_document()}, ensure_ascii=False, indent=2))
