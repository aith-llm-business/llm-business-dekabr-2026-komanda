"""Воспроизводимая проверка классификации. Запуск из корня проекта без сетевых вызовов."""
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path

from review.classification import KIND_LABELS, RISK_LABELS
from review.documents import extract_text
from review.server import _new_report


HERE = Path(__file__).resolve().parent
KITS = HERE.parents[1] / "Тестовые документы"
FRESH_HASH = "76785b68ec8c8d112cae2f2f65a3ec4ceba6363fcc7ba46056c9da57643a32d9"
ANSWERS_HASH = "4f83ea2199883a8ef9b61f5af5de9bd01fb0d444b6f35f826bd702b08b9a15e7"


def _read(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"Изменилась контрольная сумма файла {path.name}")
    return json.loads(raw)


def predict(data):
    findings = _new_report({"inputs": data, "mode": "rules"})["findings"]
    result = {}
    for item in findings:
        code = item["code"]
        if code in result:
            raise ValueError(f"Повторный код замечания {code}")
        result[code] = {"kind": item["kind"], "risk": item["risk"]}
    return result


def _pairs(reports):
    pairs = {}
    for name, items in reports.items():
        for code, labels in items.items():
            if (set(labels) != {"kind", "risk"} or labels["kind"] not in KIND_LABELS
                    or labels["risk"] not in RISK_LABELS):
                raise ValueError(f"Недопустимая разметка {name} / {code}")
            pairs[name, code] = labels
    return pairs


def score(expected, predicted):
    if expected.keys() != predicted.keys():
        raise ValueError("Наборы проверок не совпадают")
    wanted, actual = _pairs(expected), _pairs(predicted)
    common = wanted.keys() & actual.keys()
    differences = [
        {"id": name, "code": code, "expected": wanted.get((name, code)),
         "actual": actual.get((name, code))}
        for name, code in sorted(wanted.keys() | actual.keys())
        if wanted.get((name, code)) != actual.get((name, code))
    ]
    return {
        "runs": len(expected),
        "exact": sum(items == predicted[name] for name, items in expected.items()),
        "expected": len(wanted), "found": len(common),
        "missed": len(wanted) - len(common), "extra": len(actual) - len(common),
        "kind": sum(wanted[k]["kind"] == actual[k]["kind"] for k in common),
        "risk": sum(wanted[k]["risk"] == actual[k]["risk"] for k in common),
        "both": sum(wanted[k] == actual[k] for k in common),
        "differences": differences,
    }


def known():
    cases = _read(KITS / "Эталонные ответы" / "Ответы.json", ANSWERS_HASH)
    labels = json.loads((HERE / "known.json").read_bytes())
    if len(cases) != len(labels) or {c["id"] for c in cases} != labels.keys():
        raise ValueError("Список комплектов изменён")
    expected, current = {}, {}
    fields = ("contract", "template", "policy")
    formats = ("docx", "pdf")
    for case in cases:
        name = case["id"]
        if sorted(labels[name]) != sorted(i["code"] for i in case["expected"]):
            raise ValueError(f"Коды не совпали с исходными ответами для {name}")
        folder, = KITS.glob(f"*/{name}")
        docs = {}
        for index, field in enumerate(fields, 1):
            for ext in formats:
                path, = folder.glob(f"0{index} *.{ext}")
                docs[field, ext] = extract_text(path.name, path.read_bytes())
        for mix in product(formats, repeat=len(fields)):
            key = name + "/" + "-".join(mix)
            data = {field: docs[field, ext] for field, ext in zip(fields, mix, strict=True)}
            data.update(title=case["subject"], deal=case["deal"])
            expected[key] = labels[name]
            current[key] = predict(data)
    return score(expected, current)


def fresh():
    cases = _read(HERE / "fresh.json", FRESH_HASH)
    first = json.loads((HERE / "first-pass.json").read_bytes())
    expected = {c["id"]: c["expected"] for c in cases}
    if len(expected) != len(cases) or first["sha256"] != FRESH_HASH or first["mode"] != "rules":
        raise ValueError("Первый прогон и текущая серия несопоставимы")
    current = {c["id"]: predict(c["data"]) for c in cases}
    return score(expected, first["predictions"]), score(expected, current)


if __name__ == "__main__":
    os.environ["SVERKA_ENCODER"] = "off"
    first, repeat = fresh()
    print(json.dumps({"known": known(), "first": first, "repeat": repeat}, ensure_ascii=False, indent=2))
