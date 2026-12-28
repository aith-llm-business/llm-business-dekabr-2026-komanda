"""Различия в смысле близких формулировок договора. Только локальные правила."""

import pytest

from review.engine import analyze


ACT_RULE = "1.1. Приёмка без подписанного сторонами акта оказанных услуг не допускается."
PRIVACY_RULE = "1.2. Обе стороны обязаны сохранять конфиденциальность переданных сведений."
PAYMENT = "Окончательный расчёт производится в течение 30 календарных дней после подписания акта."


def check(*, service="Исполнитель готовит отчёт.", payment=PAYMENT,
          act="Стороны оформляют приёмку актом оказанных услуг.",
          privacy="Стороны обязуются не разглашать сведения о проекте."):
    return analyze({
        "title": "Договор на подготовку отчёта",
        "contract": "\n".join([
            f"1.1. {service}",
            "2.1. Стоимость услуг составляет 90 000 рублей.",
            f"2.2. {payment}",
            "2.3. Изменение цены возможно только по соглашению сторон.",
            "3.1. Срок приёмки результата составляет 5 календарных дней.",
            f"3.2. {act}",
            f"4.1. {privacy}",
        ]),
        "template": "2.1. Цена изменяется только по соглашению сторон.",
        "policy": f"{ACT_RULE}\n{PRIVACY_RULE}",
        "deal": {"amount": 90000, "payment_days": 30, "acceptance_days": 5},
    })


@pytest.mark.parametrize("clause", [
    "Приёмка без подписанного сторонами акта оказанных услуг не допускается.",
    "Не разрешается принимать результат без оформления двустороннего акта.",
    "Без составления акта оказанных услуг приёмка невозможна.",
], ids=["ban-after-act", "ban-before-act", "impossible-without-act"])
def test_prohibition_of_acceptance_without_act_requires_it(clause):
    assert check(act=clause) == []


@pytest.mark.parametrize("clause", [
    "Стороны не обязаны оформлять акт приёмки.",
    "Подписывать акт оказанных услуг стороны не обязаны.",
    "Оформление акта не является обязательным.",
    "Допускается приёмка без акта. Менять формат отчёта запрещено.",
], ids=["not-obliged", "inverted-order", "not-mandatory", "unrelated-ban"])
def test_waiver_conflicts_with_mandatory_act_in_policy(clause):
    item, = check(act=clause)
    assert (item["code"], item["severity"]) == ("act", "medium")
    assert item["quote"] == f"3.2. {clause}" and item["source_quote"] == ACT_RULE


@pytest.mark.parametrize("clause", [
    "Публикация сведений разрешается без согласия другой стороны.",
    "Стороны могут публиковать сведения о проекте без согласия контрагента.",
    "Исполнитель обязан опубликовать конфиденциальные сведения.",
    "Заказчик вправе без согласия исполнителя опубликовать материалы проекта.",
], ids=["permission-noun", "permission-verb", "mandatory-publication", "no-consent"])
def test_publication_requires_a_cited_warning(clause):
    item, = check(privacy=clause)
    assert (item["code"], item["severity"]) == ("confidentiality", "medium")
    assert item["quote"] == f"4.1. {clause}" and item["source_quote"] == PRIVACY_RULE


@pytest.mark.parametrize("clause", [
    "Ни одна из сторон не вправе публиковать сведения о проекте без согласия второй стороны.",
    "Стороны могут публиковать материалы только с письменного согласия другой стороны.",
], ids=["forbidden-without-consent", "only-with-consent"])
def test_publication_restricted_by_consent(clause):
    assert check(privacy=clause) == []


@pytest.mark.parametrize("service", [
    "Исполнитель выполняет расчёт тепловой нагрузки в течение 10 календарных дней.",
    "Срок передачи расчёта заказчику — 15 календарных дней.",
    "Срок проверки расчета составляет 7 календарных дней.",
    "Срок получения расчёта составляет 10 календарных дней.",
], ids=["calculation", "delivery", "verification", "receipt"])
def test_service_calculation_does_not_change_payment_due_date(service):
    assert check(service=service) == []


def test_service_calculation_cannot_supply_a_missing_payment_period():
    item, = check(service="Срок передачи расчёта заказчику — 15 календарных дней.",
                  payment="Оплата производится безналичным переводом.")
    assert (item["code"], item["severity"]) == ("payment", "clarify")
    assert item["quote"] == "" and item["source_quote"] == "30"


def test_wrong_final_settlement_period_cites_payment_instead_of_service():
    payment = "Окончательный расчёт производится в течение 20 календарных дней после подписания акта."
    item, = check(service="Срок передачи расчёта заказчику — 15 календарных дней.", payment=payment)
    assert (item["code"], item["severity"]) == ("payment", "high")
    assert item["quote"] == f"2.2. {payment}" and item["source_quote"] == "30"
