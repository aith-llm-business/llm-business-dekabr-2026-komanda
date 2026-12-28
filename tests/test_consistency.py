"""Воспроизводимые синтетические проверки контекста и оснований замечания."""
import json
from pathlib import Path

import pytest

from review.engine import _verify_quotes, analyze
from review.retrieval import Retriever


@pytest.fixture
def kit():
    return json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_bytes())


def change(kit, number, replacement):
    old = next(line for line in kit["contract"].splitlines() if line.startswith(number + ". "))
    quote = number + ". " + replacement if replacement else ""
    kit["contract"] = kit["contract"].replace(old, quote)
    return quote


@pytest.mark.parametrize("policy", [
    "Указать цену без права одностороннего пересмотра.",
    "Выплату согласовать без права на изменение цены одной стороной.",
    "Не разрешается повышать стоимость в одностороннем порядке.",
    "Пересмотр цены одной стороной недопустим.",
])
def test_ban_is_not_an_authorization(kit, policy):
    kit["policy"] += "\n6.1. " + policy
    assert analyze(kit) == []
    change(kit, "2.3", "Заказчик вправе по своему усмотрению снизить стоимость.")
    finding, = analyze(kit)
    assert (finding["code"], finding["severity"]) == ("price_change", "high")


@pytest.mark.parametrize("wording,severity", [
    ("Стоимость фиксирована. Однако Исполнитель вправе изменить цену без согласия Заказчика.", "clarify"),
    ("Повышение цены запрещено, но Заказчик вправе уменьшать цену самостоятельно.", "clarify"),
    ("Цена не меняется, но Исполнитель вправе повысить её в одностороннем порядке.", "clarify"),
    ("На изменение стоимости одобрение второй стороны не требуется.", "high"),
    ("Не запрещено индексировать стоимость в одностороннем порядке.", "high"),
    ("Изменение цены одной стороной возможно. Публикация отчёта запрещена.", "clarify"),
    ("Запрет на одностороннее изменение цены отсутствует.", "high"),
])
def test_distinguish_waiver_and_contradiction(kit, wording, severity):
    quote = change(kit, "2.3", wording)
    finding, = analyze(kit)
    assert (finding["code"], finding["severity"], finding["quote"]) == ("price_change", severity, quote)


def test_reference_contradiction_is_not_hidden_by_unresolved_clause(kit):
    kit["template"] += "\n6.3. Пересмотр цены обсуждается дополнительно."
    kit["policy"] += "\n6.4. Исполнитель вправе единолично изменить цену услуг."
    finding, = analyze(kit)
    assert finding["severity"] == "clarify"
    assert "6.4" in finding["reason"] and "соглашению" in finding["source_quote"]


def test_reference_contradiction_in_one_paragraph(kit):
    kit["template"] += ("\n7. Пересмотр цены запрещён. "
                        "Исполнитель может повысить цену самостоятельно.")
    finding, = analyze(kit)
    assert finding["severity"] == "clarify"
    assert finding["source"] == "Шаблон · п. 7"


def test_repeated_deadlines_show_both_values(kit):
    kit["contract"] += "\n6.3. Оплата производится через 18 календарных дней со дня подписания акта."
    finding, = analyze(kit)
    assert finding["severity"] == "clarify"
    assert all(term in finding["reason"] for term in ("2.2", "6.3", "18 календарных", "30 календарных"))


@pytest.mark.parametrize("separator", ["; ", ". ", ", а "])
def test_two_periods_in_same_clause(kit, separator):
    change(kit, "3.1", "")
    text = "Срок приёмки составляет 5 календарных дней" + separator + "оплата в течение 18 календарных дней после подписания акта."
    quote = change(kit, "2.2", text)
    finding, = analyze(kit)
    assert (finding["code"], finding["severity"], finding["quote"]) == ("payment", "high", quote)


def test_two_exclusive_payment_periods(kit):
    quote = change(kit, "2.2", "Оплата в течение 30 календарных дней после подписания акта; иначе — 45 календарных дней.")
    finding, = analyze(kit)
    assert (finding["code"], finding["severity"], finding["quote"]) == ("payment", "clarify", quote)


@pytest.mark.parametrize("text", [
    "Срок оплаты не составляет 30 календарных дней после подписания акта.",
    "Оплата не через 30 календарных дней после подписания акта.",
])
def test_payment_negation(kit, text):
    change(kit, "2.2", text)
    finding, = analyze(kit)
    assert (finding["code"], finding["severity"]) == ("payment", "clarify")


def test_review_and_retention_have_different_deadlines(kit):
    change(kit, "3.1", "Заказчик за 5 календарных дней со дня получения сводки проверяет начисления.")
    kit["contract"] += "\n9. С даты приёмки Исполнитель хранит журнал 70 календарных дней."
    assert analyze(kit) == []


@pytest.mark.parametrize("text", [
    "Стоимость часа работы — 480 000 рублей.",
    "Стоимость проверки одной записи равна 480 000 рублей.",
    "Сумма к оплате не составляет 480 000 рублей.",
])
def test_unit_rate_and_negated_values_do_not_confirm_deal(kit, text):
    quote = change(kit, "2.1", text)
    finding, = analyze(kit, {"amount": quote})
    assert (finding["code"], finding["severity"]) == ("amount", "clarify")


def test_total_follows_price_components(kit):
    change(kit, "2.1", "В стоимость входят подготовка за 80 000 рублей и съёмка за 400 000 рублей. "
                       "Итоговая стоимость работ составляет 480 000 рублей.")
    assert analyze(kit) == []


def test_model_needs_full_quote(kit):
    quote = change(kit, "2.1", "Бюджет работ равен 480 000 рублей.")
    question, = analyze(kit, {"amount": quote[5:]})
    assert question["code"] == "amount" and question["severity"] == "clarify"
    assert analyze(kit, {"amount": quote}) == []


def test_model_cannot_relabel_refund(kit):
    quote = change(kit, "2.2", "Возврат денежных средств происходит через 30 календарных дней после подписания акта.")
    finding, = analyze(kit, {"payment": quote})
    assert finding["code"] == "payment" and not finding["quote"]


@pytest.mark.parametrize("field,value", [
    ("source", "Параметры сделки · срок приёмки"),
    ("source_quote", ""),
    ("quote", ""),
    ("location", "Строка 99"),
])
def test_unsupported_numeric_coordinate_is_rejected(kit, field, value):
    change(kit, "2.1", "Цена договора составляет 500 000 рублей.")
    issue, = analyze(kit)
    result = _verify_quotes(kit, {**issue, field:value}, Retriever(kit))
    assert result["severity"] == "clarify"
    assert result["title"] == "Требуется проверка основания"


def test_missing_source_quote_is_rejected_for_policy(kit):
    change(kit, "2.3", "Исполнитель может поднять цену самостоятельно.")
    issue, = analyze(kit)
    for patch in ({"source_quote":""}, {"source":"Параметры сделки · сумма"}):
        result = _verify_quotes(kit, {**issue, **patch}, Retriever(kit))
        assert result["severity"] == "clarify"
        assert not result["quote"] and not result["source_quote"]
