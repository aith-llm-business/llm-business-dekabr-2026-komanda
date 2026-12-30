"""Проверки выгрузок на синтетических снимках без сохранения документов."""
from copy import deepcopy
from io import BytesIO

import pytest
from docx import Document

from review import amendments, documents, engine
from tools.manual_cases.scenarios import cases


@pytest.fixture
def report():
    data = next(case for case in cases() if case["id"] == "M22")
    findings = engine.analyze(data)
    for item in findings:
        item.update(status="accepted", note="Внутренняя запись")
    return dict(id="test-M22", title="Договор M22", inputs=data, findings=findings,
                mode="rules", decision="return", created_at="2026-12-01T10:00:00Z")


@pytest.fixture(params=["pdf", "docx"])
def read_export(request):
    extension = request.param
    export = documents.make_pdf if extension == "pdf" else documents.make_docx

    def read(report, **kwargs):
        raw = export(report, **kwargs)
        return " ".join(documents.extract_text(f"отчёт.{extension}", raw).split())

    return read


def test_report_counts_both_dimensions_independently(report, read_export):
    item, = report["findings"]
    report["findings"] = [
        item,
        dict(item, kind="clarify", risk="high", severity="clarify"),
        dict(item, kind="conflict", risk="high", severity="clarify"),
        dict(item, kind="deviation", risk="low", severity="medium"),
    ]
    text = read_export(report)
    assert "Типы замечаний" in text and "Уровни риска" in text
    for kind in ("Несоответствие", "Отсутствует обязательное условие", "Противоречие", "Нужно уточнить"):
        assert f"{kind} — 1" in text
    assert "Высокий риск — 2" in text and "Средний риск — 1" in text and "Низкий риск — 1" in text
    assert "Нужно уточнить · Высокий риск · Принято" in text
    assert "Несоответствие · Низкий риск · Принято" in text
    assert "Контекст · п. 3.3" in text and "по акту передачи имущества" in text


def test_legacy_report_preserves_only_known_labels(report, read_export):
    item, = report["findings"]
    item.pop("kind")
    item.pop("risk")
    report["findings"] = [dict(item, severity=value) for value in ("high", "medium", "clarify")]
    original = deepcopy(report)
    text = read_export(report)
    assert "Высокий риск — 1" in text and "Средний риск — 1" in text
    assert "Нужно уточнить · Принято" in text
    assert "Типы замечаний" not in text and "Низкий риск" not in text
    assert "Отсутствует обязательное условие" not in text
    assert report == original


@pytest.mark.parametrize("legacy", [False, True])
def test_m22_preserves_unrelated_clause_and_proposes_addition(report, read_export, legacy):
    item, = report["findings"]
    assert item["kind"] == "missing" and "акту передачи имущества" in item["quote"]
    if legacy:
        item.pop("kind")
        item.pop("risk")
    original = deepcopy(report)
    tracked = Document(BytesIO(amendments.tracked_docx(report)))
    assert not tracked._element.xpath("//w:ins | //w:del")
    assert item["quote"] in [p.text for p in tracked.paragraphs]
    comment, = tracked.comments
    assert "Добавить отдельное условие" in comment.text and item["suggestion"] in comment.text
    assert "Средний риск" in comment.text and "Внутренняя запись" not in comment.text
    assert ("Отсутствует обязательное условие" in comment.text) == (not legacy)

    protocol = read_export(report, protocol=True)
    assert "Новый пункт" in protocol and "Условие отсутствует." in protocol
    assert item["suggestion"] in protocol
    for term in ("п. 3.3", "передачи имущества", "Средний риск", "Внутренняя запись"):
        assert term not in protocol
    assert report == original

    after = {**report["inputs"], "contract": report["inputs"]["contract"] + "\n6.1. " + item["suggestion"]}
    change, = amendments.follow_up(report, dict(inputs=after, findings=[]))
    assert change["status"] == "applied" and change["before"] == ""
    assert change["location"] == "п. 6.1"


@pytest.mark.parametrize("kind,label", [
    ("missing", "Отсутствует обязательное условие"),
    ("clarify", "Нужно уточнить"),
    ("conflict", "Противоречие"),
])
def test_manual_review_even_for_complete_rewording(report, kind, label):
    item, = report["findings"]
    item.update(code="payment", kind=kind, risk="high", severity="high",
                edited_suggestion="Срок оплаты составляет 30 календарных дней.")
    tracked = Document(BytesIO(amendments.tracked_docx(report)))
    assert not tracked._element.xpath("//w:ins | //w:del")
    comment, = tracked.comments
    assert f"{label} · Высокий риск" in comment.text
    assert item["edited_suggestion"] in comment.text
