"""Контекст отрицаний, отсылок к приложениям и дополнительных сроков."""

import json
from pathlib import Path

import pytest

from review.engine import analyze


def check(number, clause):
    kit = json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_bytes())
    old = next(line for line in kit["contract"].splitlines() if line.startswith(number + " "))
    kit["contract"] = kit["contract"].replace(old, number + " " + clause)
    return analyze(kit)


def expect_finding(number, clause, code, severity):
    findings = check(number, clause)
    assert len(findings) == 1, (clause, findings)
    item = findings[0]
    assert (item["code"], item["severity"]) == (code, severity)
    assert item["quote"] == number + " " + clause
    assert item["source_quote"]


@pytest.mark.parametrize("clause", [
    "Стороны не составляют акт оказанных услуг.",
    "Приёмку подтверждает электронное письмо. Стороны не составляют акт.",
], ids=["waiver", "email"])
def test_explicit_waiver_of_act(clause):
    expect_finding("3.3.", clause, "act", "medium")


@pytest.mark.parametrize("number,clause,code", [
    ("3.3.", "Порядок подписания акта приёмки установлен в приложении № 3.", "act"),
    ("3.3.", "Требования к оформлению акта приведены в приложении № 6.", "act"),
    ("4.1.", "Обязанности сторон по неразглашению определены в приложении № 5.", "confidentiality"),
    ("4.1.", "Требования конфиденциальности изложены в приложении № 4.", "confidentiality"),
], ids=["signatures", "document", "non-disclosure", "privacy"])
def test_unavailable_appendix_leaves_an_open_question(number, clause, code):
    expect_finding(number, clause, code, "clarify")


@pytest.mark.parametrize("clause", [
    "Ни у одной из сторон нет права в одностороннем порядке изменить цену договора.",
    "Стороны исключают возможность одностороннего пересмотра цены услуг.",
    "Выставление счёта обязательно. Изменять цену в одностороннем порядке нельзя.",
], ids=["no-right", "excluded", "forbidden"])
def test_banned_unilateral_change_is_compliant(clause):
    assert check("2.3.", clause) == []


def test_permission_to_change_price_needs_review():
    clause = "При росте расходов Исполнитель вправе единолично изменить цену услуг."
    expect_finding("2.3.", clause, "price_change", "high")


@pytest.mark.parametrize("clause", [
    "Обе стороны обязуются не раскрывать сведения о проекте. Заказчик вправе передавать их третьим лицам без согласия Исполнителя.",
    "Заказчик обязан сохранять конфиденциальность. Исполнитель может свободно публиковать сведения о проекте.",
], ids=["customer-exception", "provider-exception"])
def test_confidentiality_does_not_cover_both_parties(clause):
    expect_finding("4.1.", clause, "confidentiality", "medium")


@pytest.mark.parametrize("clause", [
    "Исполнитель хранит файлы в течение 60 календарных дней с даты приёмки.",
    "Срок хранения электронной копии отчёта составляет 45 календарных дней после приёмки.",
], ids=["files", "report-copy"])
def test_retention_does_not_override_acceptance_deadline(clause):
    assert check("5.1.", clause) == []


def test_provisional_total_requires_confirmation():
    clause = "Предварительная стоимость услуг составляет 480 000 рублей."
    expect_finding("2.1.", clause, "amount", "clarify")


def test_undisclosed_agreement_is_not_a_privacy_guarantee():
    clause = "Порядок соблюдения конфиденциальности определён отдельным соглашением."
    expect_finding("4.1.", clause, "confidentiality", "clarify")
