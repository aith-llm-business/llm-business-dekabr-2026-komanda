"""Пограничные случаи для проверки суммы, сроков, сторон и источников."""

from decimal import Decimal
import json
from pathlib import Path

import pytest

from review.amounts import extract_amount
from review.engine import _verify_quotes, analyze
from review.retrieval import Retriever


@pytest.fixture
def kit():
    return json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_text(encoding="utf-8"))


def replace(kit, number, replacement):
    lines = kit["contract"].splitlines()
    index = next(i for i, text in enumerate(lines) if text.startswith(number + ". "))
    lines[index] = number + ". " + replacement if replacement else ""
    kit["contract"] = "\n".join(lines)
    return lines[index]


@pytest.mark.parametrize("price,expected", [
    ("1 021 344 (один миллион двадцать одна тысяча триста сорок четыре) рубля", "1021344"),
    ("480 000 (Четыреста восемьдесят тысяч) рублей", "480000"),
    ("480 000 рублей (четыреста восемьдесят тысяч рублей)", "480000"),
    ("четыреста восемьдесят тысяч (480 000) рублей", "480000"),
    ("сорок три тысячи двадцать один рубль", "43021"),
    ("сто девять тысяч восемьсот девяносто семь рублей", "109897"),
    ("2,035 млн рублей", "2035000"),
    ("1,5 млн рублей", "1500000"),
    ("570 тыс. руб.", "570000"),
    ("176\u202f300 ₽", "176300"),
    ("930 рублей 51 копейка", "930.51"),
    ("1 020,13 рубля", "1020.13"),
    ("240 000 рублей, в том числе 40 000 рублей НДС", "240000"),
])
def test_ruble_amounts_are_exact(price, expected):
    value, error = extract_amount(f"2.3. Общая стоимость услуг — {price}.")
    assert not error
    assert value == Decimal(expected)


@pytest.mark.parametrize("price", [
    "480 000 (четыреста восемьдесят пять тысяч) рублей",
    "480 000 (четыреста тысяч тысяч) рублей",
    "480 000 рублей (сорок восемь тысяч рублей)",
    "480 000 рублей или 580 000 рублей",
    "около 480 000 рублей",
    "480 000 рублей за час",
    "480 000 евро",
    "480 000 рублей либо 700 долларов",
    "четыреста двадцать тридцать тысяч рублей",
    "480 000,55 рубля 19 копеек",
    "480 00 рублей",
    "480 000,123 рубля",
    "0,000000001 млн рублей",
    "2,0000000000001 млн рублей",
])
def test_ambiguous_amount_is_not_accepted(kit, price):
    quote = replace(kit, "2.1", f"Общая стоимость услуг — {price}.")
    item, = analyze(kit, {"amount": quote})
    assert (item["code"], item["severity"], item["quote"]) == ("amount", "clarify", quote)


def test_written_total_can_differ_from_deal(kit):
    quote = replace(kit, "2.1", "Общая стоимость услуг — четыреста пятьдесят тысяч рублей.")
    item, = analyze(kit)
    assert item["quote"] == quote and item["severity"] == "high"
    assert "450 000" in item["reason"] and "480 000" in item["suggestion"]


def test_partial_payment_not_treated_as_full_even_with_model_hint(kit):
    quote = replace(kit, "2.1", "Бюджет первого этапа равен 480 000 рублей.")
    item, = analyze(kit, {"amount": quote})
    assert (item["code"], item["severity"]) == ("amount", "clarify")


def test_unrelated_expense_cannot_substitute_for_total(kit):
    quote = replace(kit, "2.1", "Бюджет аренды склада составляет 480 000 рублей.")
    item, = analyze(kit, {"amount": quote})
    assert item["code"] == "amount" and not item["quote"]


@pytest.mark.parametrize("text", [
    "Стороны оформляют акт о состоянии здания перед началом работ.",
    "При въезде подписывается акт передачи пропусков в день въезда.",
    "Доступ оформляется актом допуска технического персонала.",
    "Стороны подписывают акт передачи квартиры.",
    "После запуска оборудования составляется акт о выявленных недостатках.",
])
def test_unrelated_acts_never_confirm_performance(kit, text):
    quote = replace(kit, "3.3", text)
    item, = analyze(kit, {"act": quote, "acceptance": quote})
    assert item["code"] == "act" and item["severity"] == "medium"
    assert item["quote"] == quote and "другому событию" in item["reason"]


@pytest.mark.parametrize("number,text", [
    ("2.1", "За весь объём услуг Заказчик уплачивает 480 000 рублей."),
    ("2.1", "Общая цена услуг составляет 480 000 рублей, из них 5 000 рублей за доставку."),
    ("2.1", "За услуги подбора поставщика Заказчик платит Исполнителю 480 000 рублей."),
    ("2.3", "Изменение цены требует письменного соглашения обеих сторон."),
    ("2.3", "Цена изменяется только путём подписания сторонами дополнительного соглашения."),
    ("2.3", "Чтобы изменить стоимость услуг, стороны должны подписать письменное соглашение."),
    ("2.3", "Ни одна из сторон не может увеличить цену без письменного соглашения."),
    ("4.1", "Каждая сторона обязуется не сообщать посторонним лицам сведения о проекте."),
    ("4.1", "Без разрешения другой стороны сведения о проекте разглашать запрещено."),
    ("4.1", "Обязанность сохранять конфиденциальность возлагается на обе стороны."),
])
def test_equivalent_phrases(kit, number, text):
    replace(kit, number, text)
    assert analyze(kit) == []


@pytest.mark.parametrize("number,text,code,level", [
    ("2.3", "Исполнитель может единолично пересмотреть цену работ.", "price_change", "high"),
    ("2.3", "Исполнитель вправе сам поднять стоимость услуг.", "price_change", "high"),
    ("2.3", "Заказчик вправе по своему усмотрению снизить цену.", "price_change", "high"),
    ("2.3", "Одностороннее изменение цены не запрещено.", "price_change", "high"),
    ("3.3", "Вместо двусторонней приёмки составляется односторонний акт.", "act", "medium"),
    ("4.1", "Исполнителю разрешено без согласия Заказчика публиковать материалы проекта.", "confidentiality", "medium"),
    ("4.1", "Материалы проекта допускается раскрывать третьим лицам без разрешения.", "confidentiality", "medium"),
    ("4.1", "Исполнитель обязуется не раскрывать сведения о проекте.", "confidentiality", "medium"),
    ("4.1", "Обязанность не разглашать сведения о проекте возлагается лишь на заказчика.", "confidentiality", "medium"),
    ("4.1", "Стороны не обязаны сохранять конфиденциальность сведений.", "confidentiality", "medium"),
    ("2.2", "Оплата через 30 календарных дней после поступления счёта.", "payment", "clarify"),
    ("2.2", "Оплата не ранее 30 календарных дней после подписания акта.", "payment", "clarify"),
])
def test_risk_or_question_with_source(kit, number, text, code, level):
    quote = replace(kit, number, text)
    item, = analyze(kit, {code: quote})
    assert (item["code"], item["severity"], item["quote"]) == (code, level, quote)
    assert item["source_quote"]


def test_corresponding_parallel_duties_are_accepted(kit):
    replace(kit, "4.1", "Исполнитель обязан сохранять конфиденциальность сведений.")
    kit["contract"] += "\n4.2. Заказчик обязан сохранять конфиденциальность сведений."
    assert analyze(kit) == []


def test_both_numeric_and_trigger_difference_are_explained(kit):
    replace(kit, "2.2", "Оплата производится в течение 12 календарных дней с момента выставления счёта.")
    item, = analyze(kit)
    assert item["severity"] == "high" and "12" in item["reason"] and "30" in item["reason"]
    assert "подписания акта" in item["reason"]


def test_invented_citation_never_keeps_a_substantive_recommendation(kit):
    replace(kit, "2.3", "Исполнитель вправе изменить цену в одностороннем порядке.")
    original, = analyze(kit)
    idx = Retriever(kit)
    for field in ("quote", "location", "source_quote", "source"):
        result = _verify_quotes(kit, {**original, field: "Не существующая в тексте цитата"}, idx)
        assert result["severity"] == "clarify" and not result["quote"] and not result["source_quote"]
        assert result["suggestion"] != original["suggestion"]
