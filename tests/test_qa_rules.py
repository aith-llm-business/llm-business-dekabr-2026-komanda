"""Регрессии на синтетических формулировках и переносах строк."""
import json
from itertools import product
from pathlib import Path

import pytest

from review.documents import extract_text
from review.engine import analyze
from review.retrieval import LABELS, clauses


ROOT = Path(__file__).parents[1]


@pytest.fixture
def kit():
    return json.loads((ROOT / "examples/02-clean.json").read_bytes())


def test_project_budget_compared_to_deal_in_both_directions():
    case = next(c for c in json.loads((ROOT / "evaluation/challenge.json").read_bytes())
                if c["id"] == "S01")
    data = case["data"]
    assert analyze(data) == []
    initial = data["deal"]["amount"]
    for delta in (-1000, 1000):
        data["deal"]["amount"] = initial + delta
        issue, = analyze(data)
        assert (issue["code"], issue["severity"]) == ("amount", "high")
        assert issue["source_quote"] == str(initial + delta)
        assert "бюджет работ" in issue["quote"]


def replace(kit, number, body, source="contract"):
    old = next(line for line in kit[source].splitlines() if line.startswith(number + ". "))
    quote = number + ". " + body
    kit[source] = kit[source].replace(old, quote)
    return quote


@pytest.mark.parametrize("number,body,code,severity", [
    ("4.1", "Стороны обязуются не разглашать данные без согласия контрагента. "
     "Запрет не распространяется на передачу данных субподрядчикам.", "confidentiality", "medium"),
    ("4.1", "Стороны не вправе раскрывать информацию без согласия второй\nстороны. "
     "Ограничение не касается передачи информации партнёрам.", "confidentiality", "medium"),
    ("2.3", "Цена изменяется только по соглашению сторон. Исключение\r\n   "
     "составляют расценки Заказчика, которые действуют с момента опубликования.", "price_change", "high"),
    ("2.3", "Новые тарифы Исполнителя вступают в силу после их публикации.", "price_change", "high"),
    ("3.3", "Заказчик единолично подписывает акт оказанных услуг.", "act", "medium"),
    ("3.3", "Исполнитель вправе единолично подписать акт приёмки.", "act", "medium"),
    ("3.3", "Стороны не вправе подписывать акт оказанных услуг.", "act", "medium"),
    ("3.3", "Стороны подписывают акт приёмки. При отсутствии\n"
     "ответа достаточно подписи Заказчика.", "act", "medium"),
    ("3.3", "Приёмка оформляется актом. Достаточно подписи\nИсполнителя.", "act", "medium"),
    ("2.1", "Итоговый бюджет услуг составляет 505 000 рублей.", "amount", "high"),
    ("3.1", "Заказчику на рассмотрение результата отводится 12 календарных дней.", "acceptance", "medium"),
    ("2.2", "Оплата в течение 30 календарных дней со дня передачи результата.", "payment", "high"),
    ("2.2", "Оплата в течение 17 банковских дней с даты подписания акта.", "payment", "high"),
    ("2.2", "Оплата в течение 30 рабочих дней с даты подписания акта.", "payment", "clarify"),
    ("3.1", "Срок приёмки стороны согласуют после получения чертежей.", "acceptance", "clarify"),
])
def test_qualified_clause_preserves_evidence(kit, number, body, code, severity):
    quote = replace(kit, number, body)
    item, = analyze(kit)
    assert (item["code"], item["severity"]) == (code, severity)
    assert item["location"] == "п. " + number
    assert item["quote"] == quote
    assert item["source_quote"]


@pytest.mark.parametrize("number,body", [
    ("4.1", "Стороны обязаны сохранять конфиденциальность. Запрет на курение не касается партнёров."),
    ("4.1", "Стороны не раскрывают информацию партнёрам без согласия другой стороны."),
    ("4.1", "Заказчик и Исполнитель держат в тайне сведения, полученные по договору."),
    ("4.1", "Стороны обязуются не раскрывать сведения. Запрет не распространяется на передачу "
     "данных партнёрам с предварительного согласия другой стороны."),
    ("2.1", "Окончательный бюджет работ равен 480 000 рублей."),
    ("3.1", "На рассмотрение отчёта и принятие услуг Заказчику даётся 5 календарных дней."),
    ("2.3", "Цена изменяется только по соглашению сторон. "
     "Новые тарифы Исполнителя не применяются с даты публикации."),
    ("2.3", "Цена изменяется только по соглашению сторон. "
     "Согласованные сторонами тарифы Исполнителя действуют с даты публикации."),
    ("3.3", "Исполнитель не вправе единолично подписывать акт. Акт подписывают обе стороны."),
    ("3.3", "Акт подписывают обе стороны. Подписание акта единолично запрещено."),
    ("2.2", "Оплата производится в течение\n30 календарных дней после подписания акта."),
    ("2.1", "Стоимость услуг составляет 480\n000 рублей."),
])
def test_safe_conditions_remain_clean(kit, number, body):
    replace(kit, number, body)
    assert analyze(kit) == []


def test_wrapped_source_is_exact_and_archived_clause_is_excluded(kit):
    quote = replace(kit, "3.2", "Стороны обязаны оформить приёмку двусторонним\n   актом услуг.", "template")
    kit["template"] += "\nАрхивная редакция\n9.1. Акт не требуется."
    replace(kit, "3.3", "Приёмка без акта разрешена.")
    item, = analyze(kit)
    assert (item["source"], item["source_quote"]) == ("Шаблон · п. 3.2", quote)


def test_unfinished_line_stops_at_number_heading_or_blank_line():
    text = ("1.1. Условия оплаты\n1.2. Сроки расчётов\n\nвнутреннее примечание\n"
            "1.3. Стороны обязаны\n2. Сдача услуг\n2.1. Инструкция\n"
            "архивная редакция\n2.2. Приёмка без акта допускается.")
    assert [r.text for r in clauses(text, "policy")] == [
        "1.1. Условия оплаты", "1.2. Сроки расчётов", "внутреннее примечание",
        "1.3. Стороны обязаны", "2.1. Инструкция",
    ]


def test_number_prefix_and_new_header_are_not_continuations():
    text = "1.1. Условия оплаты\nп. 2.2. Срок расчёта\nприёмка:\nчерез три дня."
    assert [r.location for r in clauses(text)] == ["п. 1.1", "п. 2.2", "приёмка"]


@pytest.mark.parametrize("text", [
    "7.4. Стороны подписывают акт приёмки. При отсутствии ответа достаточно подписи Заказчика.",
    "8.3. Правила конфиденциальности определены отдельным соглашением № 16.",
    "9.1. Цена меняется по соглашению сторон. Исключение составляют тарифы Заказчика.",
])
def test_wrap_at_each_word_keeps_the_complete_quote(text):
    for index, character in enumerate(text):
        if character == " ":
            wrapped = text[:index] + "\r\n " + text[index + 1:]
            clause, = clauses(wrapped)
            assert clause.text == wrapped
            assert clause.normalized == clauses(text)[0].normalized


def test_budget_limit_is_not_a_contract_total(kit):
    replace(kit, "2.1", "Итоговый бюджет услуг не превышает 480 000 рублей.")
    item, = analyze(kit)
    assert (item["code"], item["severity"]) == ("amount", "clarify")


def test_consent_rule_is_cited_for_third_party_disclosure(kit):
    source = replace(kit, "2.3", "Стороны не раскрывают сведения третьим лицам без "
                     "письменного согласия другой стороны.", "policy")
    replace(kit, "4.1", "Стороны сохраняют конфиденциальность данных. Ограничение "
            "не распространяется на передачу данных консультантам.")
    item, = analyze(kit)
    assert item["source_quote"] == source
    assert "согласи" in item["suggestion"]


def test_asset_value_does_not_override_service_total(kit):
    kit["contract"] += ("\n6.1. Оценочная стоимость переданного микроскопа составляет 25 000 рублей. "
                        "Возврат имущества подтверждают актом возврата.")
    assert analyze(kit) == []
    quote = replace(kit, "2.1", "Общая стоимость услуг составляет 479 000 рублей.")
    item, = analyze(kit)
    assert (item["quote"], item["severity"]) == (quote, "high")


def test_conflicting_terms_cite_the_deviation_and_name_both_clauses(kit):
    quote = "7.4. Срок приёмки составляет 11 календарных дней."
    kit["contract"] += "\n" + quote
    item, = analyze(kit)
    assert (item["quote"], item["severity"]) == (quote, "clarify")
    assert "3.1" in item["reason"] and "7.4" in item["reason"]


def _check_evidence(data, findings):
    for item in findings:
        assert item["quote"] in data["contract"]
        source = item["source"].split(" · ", 1)[0]
        key = next(k for k, label in LABELS.items() if label == source)
        if key == "deal":
            assert item["source_quote"] in {str(n) for n in data[key].values()}
        else:
            assert item["source_quote"] and item["source_quote"] in data[key]


def _matched_kinds(labels, findings):
    return sum((item["severity"] == "clarify") == (labels[item["code"]]["kind"] == "clarify")
               for item in findings)


@pytest.mark.parametrize("series", ["series_y", "series_z"])
def test_frozen_labels_with_current_rules(series):
    cases = json.loads((ROOT / "evaluation" / series / "first-pass.json").read_bytes())
    matched = total = 0
    for case in cases:
        findings = analyze(case["data"])
        assert sorted(item["code"] for item in findings) == sorted(case["expected"]), case["id"]
        _check_evidence(case["data"], findings)
        total += len(findings)
        matched += _matched_kinds(case["expected"], findings)
    print(f"{series} · коды {len(cases)}/{len(cases)}, вид замечаний {matched}/{total}")


def test_manual_documents_in_all_format_combinations():
    folder = ROOT / "Тестовые документы"
    cases = json.loads((folder / "Эталонные ответы" / "Ответы.json").read_bytes())
    assert len(cases) == 30
    keys = ("contract", "template", "policy")
    extensions = ("docx", "pdf")
    matched = total = runs = 0
    for case in cases:
        directory, = folder.glob("*/" + case["id"])
        documents = {}
        for index, key in enumerate(keys, 1):
            for ext in extensions:
                path, = directory.glob(f"0{index} *.{ext}")
                documents[key, ext] = extract_text(path.name, path.read_bytes())
        expected = {item["code"]: item for item in case["expected"]}
        for formats in product(extensions, repeat=len(keys)):
            data = {key: documents[key, ext] for key, ext in zip(keys, formats, strict=True)}
            data.update(deal=case["deal"], title=case["subject"])
            findings = analyze(data)
            assert sorted(item["code"] for item in findings) == sorted(expected), (case["id"], formats)
            # В разметке комплекта пропуск всегда требует уточнения. В продукте
            # однозначное требование с известным источником сохраняет свой риск.
            differing = {f["code"]: f["severity"] for f in findings
                         if (f["severity"] == "clarify") != (expected[f["code"]]["kind"] == "clarify")}
            assert differing == {
                "M21": {"confidentiality": "medium"}, "M22": {"act": "medium"},
                "M24": {"price_change": "high"},
            }.get(case["id"], {}), (case["id"], formats)
            _check_evidence(data, findings)
            for item in findings:
                point = expected[item["code"]]["point"]
                if point:
                    assert item["location"] == "п. " + point, (case["id"], formats, item)
            runs += 1
            matched += _matched_kinds(expected, findings)
            total += len(findings)
    print(f"Комплекты DOCX и PDF · коды {runs}/{runs}, вид замечаний {matched}/{total}")
