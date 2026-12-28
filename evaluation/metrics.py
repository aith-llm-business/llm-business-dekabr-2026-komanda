"""Оценка на уровне пар (документ, тип замечания)."""

import math
import re
from statistics import mean

CODES = ("payment", "amount", "acceptance", "act", "confidentiality", "price_change")


def baseline(data):
    """Недорогой построчный поиск по ключевым словам и цифрам."""
    lines = data["contract"].lower().replace("ё", "е").splitlines()
    deal = data["deal"]
    predicted = set()
    for code, field, keyword in (
        ("payment", "payment_days", "оплат"),
        ("amount", "amount", "стоимость"),
        ("acceptance", "acceptance_days", "приемк"),
    ):
        expected = str(deal[field])
        found = False
        for line in lines:
            if keyword not in line:
                continue
            if code == "amount":
                line = re.sub(r"(?<=\d)[ \u00a0](?=\d)", "", line)
            if re.search(rf"(?<!\d){expected}(?!\d)", line):
                found = True
                break
        if not found:
            predicted.add(code)

    text = " ".join(lines)
    if not re.search(r"\bакт[а-я]*\b", text):
        predicted.add("act")
    if not any(term in text for term in ("конфиденциал", "не разглаш", "не раскрыва")):
        predicted.add("confidentiality")
    if not any(term in text for term in ("соглашению сторон", "изменение цены запрещено")):
        predicted.add("price_change")
    return predicted


def confusion(labels, predictions, codes):
    """Считаем каждую из шести проверок один раз, независимо от числа цитат."""
    counts = dict(tp=0, fp=0, fn=0, tn=0)
    for expected, actual in zip(labels, predictions, strict=True):
        for code in codes:
            if code in expected:
                key = "tp" if code in actual else "fn"
            else:
                key = "fp" if code in actual else "tn"
            counts[key] += 1
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    counts["precision"] = tp / (tp + fp) if tp + fp else 0.0
    counts["recall"] = tp / (tp + fn) if tp + fn else 0.0
    counts["f1"] = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0
    return counts


def summarize(rows):
    if not rows:
        raise ValueError("Для расчёта метрик нужен хотя бы один договор")
    expected = [set(row["expected"]) for row in rows]
    predictions = [set(row["predicted"]) for row in rows]
    times = sorted(row["ms"] for row in rows)
    errors = []
    exact = 0
    for row, gold, predicted in zip(rows, expected, predictions, strict=True):
        if gold == predicted:
            exact += 1
        if gold != predicted or row.get("failure"):
            errors.append({
                "id": row["id"], "title": row["title"],
                "missed": sorted(gold - predicted), "extra": sorted(predicted - gold),
                "failure": row.get("failure"),
            })
    count = len(rows)
    return {
        "count": count,
        **confusion(expected, predictions, CODES),
        "exact_match": exact / count,
        "mean_ms": round(mean(times), 4),
        "p95_ms": round(times[math.ceil(0.95 * count) - 1], 4),
        "failures": sum(bool(row.get("failure")) for row in rows),
        "by_code": {code: confusion(expected, predictions, [code]) for code in CODES},
        "errors": errors,
    }
