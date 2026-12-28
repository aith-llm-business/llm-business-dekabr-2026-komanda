"""Проверка бизнес-условий после отдельного прогона версии 2.1."""
import json
from hashlib import sha256
from pathlib import Path

import pytest

from review.engine import analyze
from evaluation.run import HERE, read_cases


def change_clause(number, text):
    kit = json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_bytes())
    original = next(row for row in kit["contract"].splitlines() if row.startswith(number + " "))
    kit["contract"] = kit["contract"].replace(original, number + " " + text)
    return analyze(kit)


@pytest.mark.parametrize("number, text", [
    ("2.1.", "За весь пакет работ Заказчик уплачивает 480 000 рублей."),
    ("2.3.", "Изменить цену можно лишь по взаимному согласию сторон."),
    ("2.3.", "Для пересмотра цены необходимо согласие Исполнителя и Заказчика."),
    ("3.1.", "На проверку чертежей Заказчику предоставляется 5 календарных дней."),
    ("3.1.", "Срок проверки макета Заказчиком составляет 5 календарных дней."),
    ("4.1.", "Ни Заказчик, ни Исполнитель не вправе раскрывать сведения о проекте."),
    ("4.1.", "Ни Исполнитель, ни Заказчик не вправе передавать сведения третьим лицам."),
])
def test_equal_conditions(number, text):
    assert change_clause(number, text) == []


@pytest.mark.parametrize("number, text, code, kind", [
    ("3.3.", "Приёмка оформляется актом. Нужна ли подпись исполнителя, стороны уточнят.", "act", "clarify"),
    ("2.1.", "За весь пакет услуг Заказчик платит 498 000 рублей.", "amount", "high"),
    ("3.1.", "На проверку чертежей Заказчику отводится 12 календарных дней.", "acceptance", "medium"),
    ("4.1.", "Каждая сторона вправе свободно распространять сведения третьим лицам.", "confidentiality", "medium"),
])
def test_findings_preserve_evidence(number, text, code, kind):
    item, = change_clause(number, text)
    assert (item["code"], item["severity"]) == (code, kind)
    assert item["quote"] == number + " " + text
    assert item["source_quote"]


def test_final_corpus_identity_and_separation():
    path = HERE / "final-v22.json"
    assert sha256(path.read_bytes()).hexdigest() == "96eedcfbcb3e133c9dcbd6e2293e72ec209fd078ade0c528a8724a7c7a5bb69a"
    cases = read_cases(path)
    assert len(cases) == 24 and {c["split"] for c in cases} == {"test"}
    assert sum(not c["expected"] for c in cases) == 6
    assert sum(len(c["expected"]) for c in cases) == 38
    assert len({c["data"]["template"] for c in cases}) == 4
    assert len({c["data"]["policy"] for c in cases}) == 4
    prior = {c["data"]["contract"] for name in ("golden","challenge","holdout","blind-v2","fresh-v21")
             for c in read_cases(HERE / (name + ".json"))}
    current = {c["data"]["contract"] for c in cases}
    assert len(current) == 24 and current.isdisjoint(prior)
