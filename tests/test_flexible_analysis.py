"""Регрессия для проверок с произвольным числом материалов, без моделей и API."""

from itertools import product
import json
from pathlib import Path

import pytest

from review import engine, scope
from review.retrieval import Retriever, clauses, evidence
from review.validation import DEFAULT_OPTIONS


INPUT = "Соглашение о неразглашении.\nСтороны обязуются сохранять конфиденциальность."
FREE = "1.1. Услуги оказываются безвозмездно."
PRICE = "2.1. Общая стоимость услуг 5 000 рублей."
PAYMENT = "2.2. Заказчик оплачивает услуги в течение 10 календарных дней после подписания акта."
ACCEPTANCE = "3.1. Срок приёмки составляет 12 календарных дней."
CONTRACT = "\n".join([PRICE, PAYMENT, ACCEPTANCE])


def report(contract, *, template="", policy="", deal=None, **options):
    data = dict(contract=contract, template=template, policy=policy,
                deal=deal or {}, options={**DEFAULT_OPTIONS, **options})
    rows = engine.analyze(data)
    checks = scope.supplement(data, rows)
    # Каждый код служит ключом решения. Цитату можно воспроизвести без модели.
    assert len({item["code"] for item in rows}) == len(rows)
    assert len({check["code"] for check in checks}) == len(checks)
    for row in rows:
        assert row["quote"] in contract
        key = row["source"].split(" · ")[0]
        if key == "Параметры сделки":
            assert row["source_quote"] in {str(n) for n in data["deal"].values() if n is not None}
        else:
            assert row["source_quote"] in {"Договор":contract, "Регламент":policy, "Шаблон":template}[key]
    return {row["code"]:row for row in rows}, {row["code"] for row in checks if row["scope"] == "core"}


@pytest.mark.parametrize("text", [
    INPUT, FREE, "Договор оказания услуг\nИсполнитель анализирует обращения.",
    "Стороны обмениваются материалами. Сумма штрафа составляет 5000 рублей.",
    "Договор безвозмездного оказания услуг.\n1.1. Исполнитель анализирует обращения.",
])
def test_no_prices_required(text):
    assert report(text) == ({}, set())
    assert report(text, deal={"amount": None, "payment_days": "", "acceptance_days": None}) == ({}, set())
    assert Retriever({"contract":text}).rows["deal"] == []


@pytest.mark.parametrize("with_template,with_policy,amount,payment,acceptance", list(product([False, True], repeat=5)))
def test_all_partial_bundles_compare_only_supplied_inputs(with_template, with_policy, amount, payment, acceptance):
    rows, topics = report(CONTRACT,
        template="Оформление акта обязательно." if with_template else "",
        policy="Необходимо включить условие о разрешении споров." if with_policy else "",
        deal={"amount":4000 if amount else None,
              "payment_days":8 if payment else None, "acceptance_days":1 if acceptance else None})
    wanted = {code for code, included in (("amount", amount), ("payment", payment), ("acceptance", acceptance),
              ("act", with_template), ("dispute", with_policy)) if included}
    assert set(rows) == wanted
    assert topics == wanted - {"dispute"}


@pytest.mark.parametrize("source,value,kind", [
    ("policy","Цена договора не более 6 000 рублей.", None),
    ("policy","Цена договора не более 4 000 рублей.", "deviation"),
    ("template","Цена договора 6 000 рублей.", "deviation"),
    ("template",FREE,"conflict"),
])
def test_limits_with_no_deal(source, value, kind):
    rows, topics = report(PRICE, **{source:value})
    assert topics == {"amount"}
    assert (rows["amount"]["kind"] if rows else None) == kind


def test_free_basis_compared_without_fabricated_zero():
    rows, _ = report(FREE, deal={"amount":4000})
    assert rows["amount"]["kind"] == "conflict"
    assert rows["amount"]["quote"] == FREE
    assert rows["amount"]["source_quote"] == "4000"
    assert not report(FREE, policy=FREE)[0]
    assert not report(FREE + "\nШтраф за нарушение срока 15 000 рублей.")[0]
    rows, _ = report(FREE + "\n" + PRICE)
    assert rows["conflict_amount"]["source_quote"] == FREE
    assert not report(FREE + "\n" + PRICE, contradictions=False)[0]


def test_sources_disagree():
    rows, _ = report(PRICE, template=PRICE, policy="Цена договора 7 000 рублей.")
    assert rows["amount"]["kind"] == "conflict"
    rows, _ = report(PAYMENT, policy="Срок оплаты не более 5 календарных дней.", deal={"payment_days": 10})
    assert rows["payment"]["kind"] == "conflict"


@pytest.mark.parametrize("statement,code", [
    (PRICE + "\n3. Цена договора составляет 7000 рублей.", "amount"),
    ("Общая стоимость услуг 100 000 (двести тысяч) рублей.", "amount"),
    (PAYMENT + "\nОплата через 20 календарных дней.", "payment"),
    (ACCEPTANCE + "\nПриёмка в течение 5 календарных дней.", "acceptance"),
    ("Оформление акта обязательно.\nОформление акта не требуется.", "act"),
])
def test_conflicting_contract_values(statement, code):
    rows, _ = report(statement)
    assert rows["conflict_" + code]["kind"] == "conflict"
    assert not report(statement, contradictions=False)[0]


@pytest.mark.parametrize("statement,code,side", [
    ("Заказчик перечисляет аванс 100% стоимости услуг.", "advance", "customer"),
    ("Исполнитель вправе изменить цену в одностороннем порядке.", "price_change", "customer"),
    ("Заказчик вправе в одностороннем порядке изменить цену договора.", "price_change", "provider"),
    ("Исполнитель платит штраф за каждый день нарушения.", "penalty", "provider"),
    ("Результат считается принятым при отсутствии возражений.", "silent", "customer"),
    ("Оплата осуществляется после поступления средств от третьего лица.", "dependency", "provider"),
    ("Заказчик вправе расторгнуть договор без уведомления.", "termination", "provider"),
    ("Ответственность Исполнителя не ограничена.", "liability", "provider"),
    ("Исполнитель вправе раскрывать конфиденциальные данные без согласия Заказчика.", "disclosure", "customer"),
])
def test_affected_side(statement, code, side):
    assert set(report(statement)[0]) == set(report(statement, side=side)[0]) == {"risk_" + code}
    assert not report(statement, side="customer" if side == "provider" else "provider")[0]
    assert not report(statement, risks=False)[0]


def test_non_price_terms_are_not_conflicting_prices():
    clauses = ("Сумма штрафа 1000 рублей.", "Лимит ответственности равен стоимости услуг 1000 рублей.",
               "Аванс в размере 1000 рублей.", "Стоимость услуг за час 200 рублей.")
    assert not report("\n".join([PRICE, *clauses]), deal={"amount":5000})[0]
    assert not report("Полная предоплата не требуется. Автоматическое продление запрещено.")[0]


@pytest.mark.parametrize("text,code", [
    ("Заказчик заполнит ИНН: _____", "details"),
    ("Срок работ — [указать срок]", "blanks"),
    ("Исполнитель оказывает услуги в разумный срок.", "ambiguous"),
    ("Срок определяется согласно п. 9.2 договора.", "reference"),
    ("Задание определяется приложением № 1.", "attachment"),
])
def test_completeness(text, code):
    assert "completeness_" + code in report(text)[0]
    assert not report(text, completeness=False)[0]


def test_numbered_references_and_attachments():
    text = ("1.1. Порядок указан в пункте 4.1 настоящего договора.\n4.1. См. приложение № 2.\n"
            "── Вложение 1 · скан ──\nПриложение № 2\n1.1. Срок установлен согласно п. 3.2 ст. 4 закона.")
    assert not report(text)[0]
    assert all("──" not in row.text for row in clauses(text))


def test_long_document_uses_the_end():
    title = PRICE + "\n"
    end = ("\n── Вложение 1 ──\nПриложение № 1\n90.2. Стоимость услуг 1000 рублей.\n"
           "90.3. Договор автоматически продлевается.")
    filler = "Исполнитель предоставляет заказчику инструкции по установке программного обеспечения.\n"
    text = title + (filler * 6000)[:500_000-len(title)-len(end)] + end
    assert len(text) == 500_000
    items, topics = report(text)
    assert not topics
    assert items["conflict_amount"]["quote"].startswith("90.2.")
    assert items["conflict_amount"]["source_quote"] == PRICE
    assert items["risk_renewal"]["quote"].startswith("90.3.")
    assert all(hit["source"] == "contract" for hits in evidence({"contract":text}, 1).values() for hit in hits)


def test_primary_example_keeps_three_issues_and_six_compared_topics():
    data = json.loads((Path(__file__).parents[1] / "examples/01-discrepancies.json").read_bytes())
    original = engine.analyze(data)
    rows, topics = report(data["contract"], template=data["template"], policy=data["policy"], deal=data["deal"])
    assert topics == set(scope.CORE)
    assert set(rows) == {item["code"] for item in original} == {"payment","price_change","act"}


def test_specific_ban_has_priority_over_general_renewal_note():
    items, _ = report("Договор автоматически продлевается.", policy="Автоматическое продление запрещено.")
    assert set(items) == {"renewal"}
    assert items["renewal"]["kind"] == "deviation"


def test_identical_number_of_days_can_start_from_different_events():
    text = "Срок оплаты услуг 10 календарных дней после выставления счёта."
    items, _ = report(text, template=PAYMENT)
    assert items["payment"]["kind"] == "clarify"
    assert items["payment"]["source_quote"] == PAYMENT
    assert "conflict_payment" in report(text + "\n" + PAYMENT)[0]
    assert not report(PAYMENT, template=PAYMENT)[0]


@pytest.mark.parametrize("qualifier,conflict", [
    ("с письменного согласия другой стороны", False),
    ("по предварительному письменному согласию заказчика", False),
    ("при наличии согласия сторон", False),
    ("без письменного согласия заказчика", True),
    ("с письменного согласия или без него", True),
])
def test_confidentiality_consent_exception(qualifier, conflict):
    issues, _ = report("1.1. Стороны обязуются не раскрывать сведения о совместной работе третьим лицам.\n"
                       "1.2. Разглашение допускается " + qualifier + ".")
    assert ("conflict_confidentiality" in issues) is conflict
