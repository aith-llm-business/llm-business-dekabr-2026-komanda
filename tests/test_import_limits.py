"""Проверка лимитов на маленьких синтетических документах."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from pypdf import PdfReader, get_configuration
from reportlab.pdfgen.canvas import Canvas

from review import documents


def word(body):
    output = BytesIO()
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'{body}</w:document>')
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml.encode("utf-8"))
    return output.getvalue()


def pdf():
    output = BytesIO()
    doc = Canvas(output, pageCompression=1)
    for title in ("Part A", "Part B"):
        doc.drawString(50, 50, title)
        doc.showPage()
    doc.save()
    return output.getvalue()


def test_word_stream_keeps_paragraphs_tabs_breaks_and_utf8():
    raw = word(
        "<w:body><w:p><w:r><w:t>Один</w:t><w:tab/><w:t>Два</w:t>"
        "<w:br/><w:t>Три</w:t></w:r></w:p><w:p><w:r><w:t>Четыре</w:t></w:r></w:p></w:body>"
    )
    assert documents.extract_text("услуги.docx", raw) == "Один\tДва\nТри\nЧетыре"


def test_word_element_budget(monkeypatch):
    raw = word("<w:body><w:p><w:r><w:t>Текст</w:t></w:r></w:p></w:body>")
    monkeypatch.setattr(documents, "MAX_DOCX_ELEMENTS", 4)
    with pytest.raises(ValueError, match="сложная структура"):
        documents.extract_text("договор.docx", raw)


@pytest.mark.parametrize("body", [
    "<w:p><w:r><w:t>Фрагмент</w:t></w:r></w:p>",
    "<w:body/><w:body/>",
])
def test_word_requires_single_document_body(body):
    with pytest.raises(ValueError, match="структуру DOCX"):
        documents.extract_text("договор.docx", word(body))


@pytest.mark.parametrize("kind", ["ins", "del", "moveFrom", "moveTo"])
def test_word_requires_resolved_revisions(kind):
    raw = word(f"<w:body><w:p><w:{kind}><w:r><w:t>Условие</w:t></w:r></w:{kind}></w:p></w:body>")
    with pytest.raises(ValueError, match="исправления"):
        documents.extract_text("проект.docx", raw)


def test_pdf_page_and_total_content_limits_are_local_to_import(monkeypatch):
    before = get_configuration()
    raw = pdf()
    assert documents.extract_text("условия.pdf", raw) == "Part A\nPart B"
    with PdfReader(BytesIO(raw)) as reader:
        sizes = [len(page.get_contents().get_data()) for page in reader.pages]
    for key, budget in [("MAX_PDF_PAGE_BYTES", max(sizes)), ("MAX_PDF_CONTENT_BYTES", sum(sizes))]:
        with monkeypatch.context() as limits:
            limits.setattr(documents, key, budget - 1)
            with pytest.raises(ValueError, match="объём данных"):
                documents.extract_text("условия.pdf", raw)
            assert get_configuration() == before
            limits.setattr(documents, key, budget)
            assert documents.extract_text("условия.pdf", raw) == "Part A\nPart B"
            assert get_configuration() == before


def test_txt_preserves_limit_and_rejects_excess_before_decoding(monkeypatch):
    monkeypatch.setattr(documents, "MAX_CHARS", 8)
    assert documents.extract_text("вход.txt", "Договор.".encode("utf-8-sig")) == "Договор."
    with pytest.raises(ValueError, match="символов"):
        documents.extract_text("вход.txt", b" " * 36 + b"draft")


@pytest.mark.parametrize("value", ["%PDF-1.6", " \n%PDF-1.5", "Текст\x0b", "Текст\ufffe"])
def test_txt_rejects_wrong_format_and_unreadable_characters(value):
    with pytest.raises(ValueError, match="расширение|символы"):
        documents.extract_text("договор.txt", value.encode("utf-8-sig"))
