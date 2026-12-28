"""Валидация замороженной разметки серии Y без обращения к движку и моделям."""

from collections import Counter
import hashlib
import json
from pathlib import Path


BASE = Path(__file__).resolve().parent
FIELDS = {
    "amount": "amount",
    "payment": "payment_days",
    "acceptance": "acceptance_days",
    "act": None,
    "price_change": None,
    "confidentiality": None,
}


def require(ok, label):
    if not ok:
        raise ValueError(f"Ошибка сверки серии Y. Проверьте {label}")


def verify():
    manifest = (BASE / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    names = {"first-pass.json", "evidence.json", "protocol.md", "verify.py"}
    for row in manifest:
        digest, name = row.split("  ", 1)
        require(name in names, "состав манифеста")
        names.remove(name)
        require(hashlib.sha256((BASE / name).read_bytes()).hexdigest() == digest, name)
    require(not names, "полноту манифеста")

    cases = json.loads((BASE / "first-pass.json").read_text(encoding="utf-8"))
    evidence = json.loads((BASE / "evidence.json").read_text(encoding="utf-8"))
    ids = [f"Y{number:02d}" for number in range(1, 21)]
    require([case["id"] for case in cases] == ids, "порядок и уникальность идентификаторов")
    require(set(evidence) == set(ids), "идентификаторы оснований")
    require(len({case["data"]["contract"] for case in cases}) == 20, "уникальность договоров")
    kinds, codes = Counter(), Counter()
    clean = missing = 0
    for case in cases:
        key = case["id"]
        data = case["data"]
        expected = case["expected"]
        require(set(data) == {"title", "contract", "template", "policy", "deal"}, key)
        require(case["split"] == "test" and case["cohort"] == "added", key)
        require(data["title"] == case["title"] == data["contract"].splitlines()[0], key)
        require(set(data["deal"]) == {field for field in FIELDS.values() if field}, key)
        require(set(case["locations"]) == set(evidence[key]) == set(FIELDS), key)
        require(set(expected) <= set(FIELDS), key)
        clean += not expected
        for code, field in FIELDS.items():
            dest = f"{key} / {code}"
            ref = evidence[key][code]
            require(set(ref) == {"contract", "policy", "template", "deal"}, dest)
            deal = {"field": field, "value": data["deal"][field]} if field else None
            require(ref["deal"] == deal, dest)
            point = case["locations"][code]
            if code in expected:
                label = expected[code]
                require(label["kind"] in {"deviation", "clarify"} and label["reason"].strip(), dest)
                codes[code] += 1
                kinds[label["kind"]] += 1
            if point is None:
                missing += 1
                require(ref["contract"] is None and expected[code]["kind"] == "clarify", dest)
            else:
                require(point == ref["contract"]["point"], dest)
            for source in ("contract", "policy", "template"):
                if source == "contract" and point is None:
                    continue
                number = ref[source]["point"]
                quote = ref[source]["quote"]
                rows = data[source].splitlines()
                require(type(number) is int and 1 <= number < len(rows), f"{dest} / {source}")
                require(rows[number] == f"{number}. {quote}" and quote.strip(), f"{dest} / {source}")
    require(codes == Counter({code: 5 for code in FIELDS}), "распределение кодов")
    require(kinds == Counter(deviation=15, clarify=15), "распределение видов замечаний")
    require(clean == 5 and missing == 7, "чистые договоры и отсутствующие условия")
    return "Серия Y. 20 договоров, 120 условий, 30 замечаний. Хеши, ссылки и цитаты совпали."


if __name__ == "__main__":
    print(verify())
