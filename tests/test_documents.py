from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from pypdf import PdfReader, PdfWriter

from review.documents import MAX_BYTES, MAX_CHARS, extract_text, make_docx, make_pdf


@pytest.fixture
def snapshot():
    return {
        "id": "ef7123ac-fde6-4b24-b515-c02c32dbeec2",
        "title": "Договор № 24-У",
        "created_at": "2026-12-10T22:15:00Z",
        "decision": "return",
        "mode": "fallback",
        "comment": "Сверить новую редакцию.",
        "inputs": {
            "contract": "ООО «Маяк» & ООО «Север»\nСрок оплаты составляет 15 дней.",
            "deal": {"amount": 480000, "payment_days": 30, "acceptance_days": 5},
        },
        "findings": [{
            "code": "payment",
            "title": "Срок оплаты отличается",
            "severity": "high",
            "location": "Пункт 2.2",
            "quote": "Срок оплаты составляет 15 дней.",
            "source": "Карточка сделки",
            "source_quote": "30 дней",
            "reason": "Срок короче согласованного.",
            "suggestion": "Заменить 15 на 30.",
            "edited_suggestion": "Установить 30 дней после подписания акта.",
            "status": "accepted",
            "note": "Согласовано <внутри> & проверено.",
        }],
    }


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-8", "cp1251"])
def test_txt(encoding):
    raw = "Услуги\r\nДоговор № 4".encode(encoding)
    assert extract_text("вход.TXT", raw) == "Услуги\nДоговор № 4"


def test_docx_preserves_table_order():
    doc = Document()
    doc.add_paragraph("Стороны")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Заказчик"
    table.cell(0, 1).text = "Исполнитель"
    doc.add_paragraph("Условия")
    output = BytesIO()
    doc.save(output)
    assert extract_text("таблица.docx", output.getvalue()).splitlines() == [
        "Стороны", "Заказчик", "Исполнитель", "Условия",
    ]


@pytest.mark.parametrize("filename,raw", [
    ("test.doc", b"word"),
    ("bad.docx", b"broken zip"),
    ("bad.pdf", b"broken pdf"),
    ("file.txt", b""),
    ("file.txt", b"Test\x00\x02"),
    ("file.txt", b"x" * (MAX_CHARS + 1)),
    ("file.txt", b"x" * (MAX_BYTES + 1)),
    ("file.txt", b"%PDF-1.6"),
])
def test_bad_files_raise_clear_errors(filename, raw):
    with pytest.raises(ValueError, match="[А-Яа-я]"):
        extract_text(filename, raw)


def test_docx_expansion_limit():
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b" " * (13 * 1024 * 1024))
    with pytest.raises(ValueError, match="большой документ"):
        extract_text("compressed.docx", output.getvalue())


def test_encrypted_pdf_and_pdf_without_text():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=300)
    output = BytesIO()
    writer.write(output)
    with pytest.raises(ValueError, match="распознавание"):
        extract_text("blank.pdf", output.getvalue())
    writer.encrypt("example")
    protected = BytesIO()
    writer.write(protected)
    with pytest.raises(ValueError, match="паролем"):
        extract_text("locked.pdf", protected.getvalue())


@pytest.mark.parametrize("extension,export", [("pdf", make_pdf), ("docx", make_docx)])
def test_report_roundtrip_includes_audit_trail(snapshot, extension, export):
    raw = export(snapshot)
    text = " ".join(extract_text(f"отчёт.{extension}", raw).split())
    for expected in (
        "Договор № 24-У", "11.12.2026 в 01:15", "Резервная проверка", "Вернуть на доработку",
        "Сверить новую редакцию.", "480 000 руб.", "Высокий риск", "Принято", "Пункт 2.2",
        "Срок оплаты составляет 15 дней.", "Карточка сделки", "30 дней",
        "Заменить 15 на 30.", "Установить 30 дней после подписания акта.",
        "Согласовано <внутри> & проверено.", "ООО «Маяк» & ООО «Север»",
    ):
        assert expected in text
    if extension == "docx":
        saved = Document(BytesIO(raw))
        assert "PAGE" in saved.sections[0].footer._element.xml
        assert any(p.style.name == "Heading 1" for p in saved.paragraphs)
    else:
        pages = PdfReader(BytesIO(raw)).pages
        assert len(pages) == 2
        assert "Страница 2" in pages[1].extract_text()


def test_long_text_and_empty_findings(snapshot):
    snapshot.update(findings=[], decision="pending", mode="rules")
    snapshot["inputs"]["contract"] = "Условие " * 3000 + "Конец документа."
    pdf = PdfReader(BytesIO(make_pdf(snapshot)))
    assert len(pdf.pages) > 3
    assert "отклонений не найдено" in pdf.pages[0].extract_text()
    assert "Конец документа." in pdf.pages[-1].extract_text()
    assert extract_text("результат.docx", make_docx(snapshot)).endswith("Конец документа.")
