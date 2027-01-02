"""Локальное чтение документов и два представления одного снимка проверки."""

import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .classification import KIND_LABELS, RISK_LABELS, kind_of, risk_of

# Каждый файл читается в отдельном процессе с ограниченным временем.
# Подключаем только парсер своего формата. Экспорт загружается по запросу.
if TYPE_CHECKING:
    from pypdf import PdfReader


MAX_BYTES = 50 * 1024 * 1024
MAX_CHARS = 500_000
MAX_PDF_PAGES = 300
MAX_DOCX_XML = 12 * 1024 * 1024
MAX_DOCX_ELEMENTS = 200_000
MAX_PDF_PAGE_BYTES = 2 * 1024 * 1024
MAX_PDF_CONTENT_BYTES = 12 * 1024 * 1024
TEXT_LIMIT_MESSAGE = "В документе больше 500 000 символов. Сократите текст и повторите загрузку."
INDIGO, INK, SLATE = "293875", "192238", "50617A"
MSK = timezone(timedelta(hours=3))


class _InputError(ValueError):
    """Понятное сообщение для пользователя, в отличие от ошибки парсера."""


def _docx_text(raw: bytes) -> str:
    # Читаем только основной документ. Изображения и внешние связи не загружаем.
    if not raw.startswith(b"PK\x03\x04"):
        raise _InputError("Проверьте формат DOCX.")
    with ZipFile(BytesIO(raw)) as archive:
        if len(archive.infolist()) > 4096 or archive.namelist().count("word/document.xml") != 1:
            raise _InputError("Не удалось определить основной текст Word. Сохраните документ заново.")
        info = archive.getinfo("word/document.xml")
        if info.file_size > MAX_DOCX_XML:
            raise _InputError("Слишком большой документ Word. Сохраните его как TXT.")
        if info.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or info.flag_bits & 1:
            raise _InputError("Сохраните документ в обычном формате DOCX без пароля.")
        with archive.open(info) as source:
            return _word_body(source)


def _word_body(source) -> str:
    from docx.oxml.ns import qn
    from lxml import etree

    # Читаем по частям и освобождаем пройденные узлы, сохраняя порядок абзацев и ячеек.
    parser = etree.iterparse(
        source, events=("start", "end"), resolve_entities=False, no_network=True,
        load_dtd=False, huge_tree=False, remove_comments=True, remove_pis=True,
    )
    revisions = {qn(tag) for tag in ("w:del", "w:ins", "w:moveFrom", "w:moveTo")}
    separators = {qn("w:p"): "\n", qn("w:tab"): "\t", qn("w:br"): "\n", qn("w:cr"): "\n"}
    invalid = "Не удалось прочитать структуру DOCX. Сохраните документ заново."
    elements = size = 0
    has_body = in_body = False
    text = []
    for event, node in parser:
        if event == "start":
            elements += 1
            if elements > MAX_DOCX_ELEMENTS:
                raise _InputError("Слишком сложная структура DOCX. Сохраните документ как TXT.")
            if elements == 1 and (node.tag != qn("w:document") or node.getroottree().docinfo.doctype):
                raise _InputError(invalid)
            if node.tag == qn("w:body"):
                if has_body or node.getparent().tag != qn("w:document"):
                    raise _InputError(invalid)
                has_body = in_body = True
            elif node.tag in revisions:
                raise _InputError("В документе есть исправления. Примите или отклоните их в Word перед загрузкой.")
            continue
        if node.tag == qn("w:body"):
            in_body = False
        if in_body:
            part = node.text if node.tag == qn("w:t") else separators.get(node.tag)
            if part:
                size += len(part)
                # После удаления отступов и конечных переводов строк проверим точный размер.
                if size > 2 * MAX_CHARS:
                    raise _InputError(TEXT_LIMIT_MESSAGE)
                text.append(part)
        node.clear()
        if node.getprevious() is not None:
            del node.getparent()[0]
    if not has_body:
        raise _InputError(invalid)
    return "".join(text)


def _pdf_text(raw: bytes, recognized: list[int]) -> str:
    from pypdf import PdfReader, apply_configuration

    if not raw.startswith(b"%PDF-"):
        raise _InputError("Проверьте формат PDF.")
    # Ограничения действуют только на разбор текущего файла. Внешний декодер отключён.
    with apply_configuration(
        maximum_declared_stream_length=MAX_BYTES, array_based_stream_maximum_output_length=MAX_BYTES,
        zlib_maximum_output_length=MAX_BYTES, lzw_maximum_output_length=MAX_BYTES,
        brotli_maximum_output_length=MAX_BYTES, run_length_maximum_output_length=MAX_BYTES,
        jbig2dec_binary=None, image_maximum_buffer_size=MAX_BYTES,
        stream_decoding_work_maximum_length=4 * MAX_BYTES, stream_parsing_work_maximum_count=200_000,
        page_tree_maximum_entries=1_000, page_tree_maximum_page_entries=5_000,
        xform_maximum_invocations_per_extraction=500,
    ), PdfReader(BytesIO(raw), strict=True, xref_stream_maximum_entries=100_000) as reader:
        return _pdf_pages(reader, raw, recognized)


def _pdf_pages(reader: "PdfReader", raw: bytes, recognized: list[int]) -> str:
    if reader.is_encrypted:
        raise _InputError("PDF защищён паролем. Загрузите копию без защиты.")
    if len(reader.pages) > MAX_PDF_PAGES:
        raise _InputError("PDF содержит больше 300 страниц. Разделите документ на части.")
    from contextlib import ExitStack
    from .ocr import Scanner, has_scan

    pages = []
    size = total_bytes = 0
    with ExitStack() as stack:
        scanner = None
        for index, page in enumerate(reader.pages, start=1):
            contents = page.get_contents()
            page_bytes = len(contents.get_data()) if contents is not None else 0
            total_bytes += page_bytes
            if page_bytes > MAX_PDF_PAGE_BYTES or total_bytes > MAX_PDF_CONTENT_BYTES:
                raise _InputError("Слишком большой объём данных в PDF. Сохраните текст как TXT или DOCX.")
            body = page.extract_text().strip()
            if has_scan(page, body, contents):
                if scanner is None:
                    scanner = stack.enter_context(Scanner())
                    scanner.open_pdf(raw, len(reader.pages))
                body = scanner.page(index)
                recognized.append(index)
            if body:
                size += len(body) + bool(pages)
                if size > MAX_CHARS:
                    raise _InputError(TEXT_LIMIT_MESSAGE)
                pages.append(body)
    return "\n".join(pages)


def _plain_text(raw: bytes) -> str:
    # До четырёх байт на символ UTF-8 плюс необязательная метка кодировки.
    if len(raw) > 4 * MAX_CHARS + 3:
        raise _InputError(TEXT_LIMIT_MESSAGE)
    if raw.removeprefix(b"\xef\xbb\xbf").lstrip().startswith((b"PK\x03\x04", b"%PDF-")):
        raise _InputError("У файла неверное расширение. Укажите исходный формат документа.")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1251")


def extract_text(filename: str, raw: bytes) -> str:
    return extract_with_info(filename, raw)[0]


def extract_with_info(filename: str, raw: bytes) -> tuple[str, list[int]]:
    """Извлекает текст без записи файла на диск. Направляет ошибки парсера в ValueError."""
    if len(raw) > MAX_BYTES:
        raise ValueError("Размер файла превышает 50 МБ.")
    if not raw:
        raise ValueError("Файл пуст.")
    if not filename or len(filename) > 255 or re.search(r"[\x00-\x1f\x7f]", filename):
        raise ValueError("Проверьте имя файла и его расширение.")
    extension = Path(filename).suffix.lower()
    recognized = []
    try:
        if extension == ".pdf":
            text = _pdf_text(raw, recognized)
        elif extension in {".jpg", ".jpeg", ".png"}:
            from .ocr import Scanner
            with Scanner() as scanner:
                text = scanner.image(raw, extension)
            recognized.append(1)
        elif extension == ".docx":
            text = _docx_text(raw)
        elif extension == ".txt":
            text = _plain_text(raw)
        else:
            raise _InputError("Загрузите файл TXT, DOCX, PDF, PNG или JPEG.")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    except _InputError:
        raise
    except Exception as exc:
        # Повреждённые контейнеры, XML и PDF вызывают разные исключения библиотек.
        raise ValueError(f"Не удалось прочитать {extension[1:].upper()}. Проверьте формат и целостность файла.") from exc
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffd-\uffff]", text):
        raise ValueError("Обнаружены нечитаемые символы. Пересохраните текст в UTF-8.")
    text = text.strip()
    if len(text) > MAX_CHARS:
        raise ValueError(TEXT_LIMIT_MESSAGE)
    if not text or not any(c.isalpha() for c in text):
        raise ValueError("Нет читаемого текста. Для скана сначала выполните распознавание.")
    return text, recognized


DECISIONS = {
    "pending": "Решение сотрудника ожидается",
    "return": "Вернуть на доработку",
    "forward": "Передать на внутреннее согласование",
}
METHODS = {
    "rules": "Проверка по правилам",
    "llm": "Проверка с ИИ и по правилам",
    "disputa": "Проверка через Disputa и по правилам",
    "fallback": "Резервная проверка по правилам без ИИ",
}
STATUSES = {"pending": "Ожидает решения", "accepted": "Принято", "dismissed": "Отклонено"}


def _finding_labels(item):
    kind = KIND_LABELS.get(kind_of(item))
    if not kind and item.get("severity") == "clarify":
        # Сохраняем пометку из старого отчёта без присвоения типа или риска.
        kind = KIND_LABELS["clarify"]
    return " · ".join(filter(None, (kind, RISK_LABELS.get(risk_of(item)))))


def _is_addition(item):
    """Цитата может объяснять пропуск, но не задавать текст для замены."""
    kind = kind_of(item)
    if kind:
        return kind == "missing"
    if item.get("code") == "act" and item["quote"]:
        # В старых отчётах встречается цитата об акте другого назначения.
        from .engine import _other_act
        from .retrieval import Clause

        return _other_act(Clause(item["quote"], item["location"]).normalized)
    return False


def _protocol_row(item):
    location = item["location"]
    if _is_addition(item):
        if item["quote"]:
            location = "Новый пункт"
        original = "Условие отсутствует."
    else:
        original = _without_duplicate_number(location, item["quote"]) or "Условие не найдено."
    return location, original, item.get("edited_suggestion") or item["suggestion"]


def _without_duplicate_number(label, text):
    match = re.search(r"п\. (\d+(?:\.\d+)*)$", label or "")
    if match:
        return re.sub(r"^(?:п\.\s*)?" + re.escape(match[1]) + r"[.)]?\s+", "", text, count=1)
    return text


def _report_blocks(report: dict, protocol=False):
    """Единый порядок полей в PDF и редактируемом документе."""
    created = datetime.fromisoformat(report["created_at"].replace("Z", "+00:00"))
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    findings = report["findings"]
    deal = report["inputs"]["deal"]
    reviewed = sum(item["status"] != "pending" for item in findings)
    if protocol:
        yield "title", "", "Протокол разногласий"
        yield "heading", "", report["title"]
        accepted = [item for item in findings if item["status"] == "accepted"]
        yield "meta", "", f"Проект от {created.astimezone(MSK):%d.%m.%Y}   ·   Редакция договора {report.get('version', 1)}"
        if not accepted:
            yield "body", "", "Пока нет принятых предложений."
        else:
            yield "body", "", "Предложения сотрудника для обсуждения сторонами. Согласованную редакцию стороны определяют совместно."
            yield "grid", "", [
                ("Пункт", "Исходная редакция", "Предлагаемая редакция"),
                *(_protocol_row(x) for x in accepted),
            ]
        yield "heading", "", "Решение сторон"
        yield "body", "", "_________________________________________________________________"
        yield "body", "", "Заказчик ____________________              Исполнитель ____________________"
        return
    yield "title", "", report["title"]
    yield "meta", "", f"{created.astimezone(MSK):%d.%m.%Y в %H:%M} МСК. {METHODS[report['mode']]}."
    if report.get("automatic"):
        yield "meta", "", "Автоматический выбор. " + report["automatic"]["message"]
    if report.get("warning"):
        yield "body", "Ограничения проверки", report["warning"]
    decision = "Согласован" if (report.get("approval") or {}).get("status") == "approved" else DECISIONS[report["decision"]]
    yield "heading", "", decision
    if report.get("comment"):
        yield "body", "Комментарий сотрудника", report["comment"]
    if report["inputs"].get("options"):
        from .legal import scope_lines
        for label, details in scope_lines(report):
            yield "body", label, details
    terms = []
    if deal.get("amount") is not None:
        terms.append(f"{deal['amount']:,} руб.".replace(",", " "))
    if deal.get("payment_days") is not None:
        terms.append(f"Срок оплаты после подписания акта — {deal['payment_days']} календ. дн.")
    if deal.get("acceptance_days") is not None:
        terms.append(f"Срок приёмки — {deal['acceptance_days']} календ. дн.")
    if terms:
        yield "body", "Условия сделки", " ".join(terms)
    if not findings:
        yield "body", "", "По проверенным условиям отклонений не найдено. Итоговое решение принимает сотрудник."
    else:
        yield "body", "Замечания", f"Рассмотрено {reviewed} из {len(findings)}."
        for heading, labels, key in (
            ("Типы замечаний", KIND_LABELS, kind_of),
            ("Уровни риска", RISK_LABELS, risk_of),
        ):
            counts = Counter(key(item) for item in findings)
            parts = [f"{label} — {counts[k]}" for k, label in labels.items() if counts[k]]
            if parts:
                if counts[None]:
                    parts.append(f"Без отметки — {counts[None]}")
                yield "body", heading, ". ".join(parts) + "."
        yield "grid", "", [
            ("Пункт", "Замечание", "Решение"),
            *((x["location"], f"{x['title']}\n{_finding_labels(x)}", STATUSES[x["status"]]) for x in findings),
        ]
    for number, item in enumerate(findings, start=1):
        yield "heading", "", f"{number}. {item['title']}"
        yield "meta", "", " · ".join(filter(None, (_finding_labels(item), STATUSES[item["status"]]))) + "."
        location = item["location"] or "Договор"
        if item["quote"] and _is_addition(item):
            location = f"Контекст · {location}"
        yield "evidence", location, _without_duplicate_number(item["location"], item["quote"]) or "Условие не найдено."
        yield "evidence", item["source"] or "Основание", _without_duplicate_number(item["source"], item["source_quote"])
        if item.get("law_url"):
            yield "meta", "", "Редакция источника от " + item["law_version"] + " · " + item["law_url"]
        yield "evidence", "Причина", item["reason"]
        yield "body", "Предложение", item["suggestion"]
        if item.get("edited_suggestion") and item["edited_suggestion"] != item["suggestion"]:
            yield "body", "Редакция сотрудника", item["edited_suggestion"]
        if item.get("note"):
            yield "body", "Комментарий сотрудника", item["note"]
    yield "break", "", ""
    yield "title", "", "Исходный текст договора"
    for line in report["inputs"]["contract"].splitlines():
        if line.strip():
            yield "original", "", line


def _clean(value: str) -> str:
    return re.sub(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", value)


def _register_fonts() -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if "Sverka" in pdfmetrics.getRegisteredFontNames():
        return
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for folder, regular, bold in (
        (Path(__file__).resolve().parents[1] / "fonts", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
        (windows, "segoeui.ttf", "segoeuib.ttf"),
        (windows, "arial.ttf", "arialbd.ttf"),
        (Path("/usr/share/fonts/truetype/dejavu"), "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
        (Path("/System/Library/Fonts/Supplemental"), "Arial.ttf", "Arial Bold.ttf"),
    ):
        if (folder / regular).is_file() and (folder / bold).is_file():
            pdfmetrics.registerFont(TTFont("Sverka-Bold", str(folder / bold)))
            pdfmetrics.registerFont(TTFont("Sverka", str(folder / regular)))
            return
    raise RuntimeError("Для экспорта PDF установите шрифты Segoe UI, Arial или DejaVu Sans.")


def make_pdf(report: dict, *, protocol=False) -> bytes:
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle, Spacer

    _register_fonts()
    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=A4, title=_clean(report["title"]), author="Сверка",
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=23 * mm, bottomMargin=21 * mm,
    )
    styles = {}
    for name, font_size, leading, color, before, after in (
        ("title", 20, 25, INDIGO, 0, 7),
        ("heading", 13, 17, INDIGO, 10, 4),
        ("meta", 9.5, 13, SLATE, 0, 6),
        ("body", 10.5, 14.5, INK, 0, 5),
        ("original", 10.5, 15, INK, 0, 6),
    ):
        styles[name] = ParagraphStyle(
            name, fontName="Sverka-Bold" if name in {"heading", "title"} else "Sverka",
            fontSize=font_size, textColor=colors.HexColor("#" + color), leading=leading,
            spaceBefore=before, spaceAfter=after, keepWithNext=name in {"heading", "title", "meta"},
            allowWidows=False, allowOrphans=False,
        )
    styles["evidence"] = ParagraphStyle("evidence", parent=styles["body"], keepWithNext=True)

    def page_frame(canvas, doc):
        width, height = A4
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#" + INDIGO))
        canvas.setFont("Sverka-Bold", 12)
        canvas.drawString(doc.leftMargin, height - 14 * mm, "Сверка")
        canvas.setFont("Sverka", 9)
        canvas.setFillColor(colors.HexColor("#" + SLATE))
        canvas.drawRightString(width - doc.rightMargin, height - 14 * mm, "Протокол разногласий" if protocol else "Отчёт о проверке договора")
        canvas.drawString(doc.leftMargin, 12 * mm, f"Проверка № {report['id'][:8]}")
        canvas.drawRightString(width - doc.rightMargin, 12 * mm, f"Страница {doc.page}")
        canvas.setLineWidth(0.6)
        canvas.setStrokeColor(colors.HexColor("#CFD5E4"))
        for y in (height - 18 * mm, 17 * mm):
            canvas.line(doc.leftMargin, y, width - doc.rightMargin, y)
        canvas.restoreState()

    story = []
    for kind, label, value in _report_blocks(report, protocol):
        if kind == "break":
            story.append(PageBreak())
            continue
        if kind == "grid":
            widths = [30, 65, 75] if protocol else [35, 91, 44]
            header = ParagraphStyle("column-title", fontName="Sverka-Bold", fontSize=9, leading=12,
                                    textColor=colors.white)
            cell = ParagraphStyle("column-text", fontName="Sverka", fontSize=9.5, leading=13,
                                  textColor=colors.HexColor("#"+INK))
            rows = [[Paragraph(escape(_clean(text)).replace("\n", "<br/>"), cell if i else header)
                     for text in row] for i, row in enumerate(value)]
            grid = Table(rows, colWidths=[w * mm for w in widths], repeatRows=1, splitInRow=1)
            grid.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + INDIGO)),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#EFF3FA"), colors.white]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 6 if protocol else 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6 if protocol else 4),
                ("LINEBELOW", (0, 1), (-1, -1), .5, colors.HexColor("#DEE5F1")),
            ]))
            story.extend([grid, Spacer(1, 6)])
            continue
        prefix = f'<font name="Sverka-Bold">{escape(_clean(label))}</font>  ' if label else ""
        content = escape(_clean(value)).replace("\n", "<br/>")
        story.append(Paragraph(prefix + content, styles[kind]))
    document.build(story, onFirstPage=page_frame, onLaterPages=page_frame)
    return output.getvalue()


def make_docx(report: dict, *, protocol=False) -> bytes:
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    doc = Document()
    doc.core_properties.author = "Сверка"
    doc.core_properties.title = _clean(report["title"])[:255]
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(20)
    section.top_margin = section.bottom_margin = Mm(22)
    for name, size, color in (
        ("Normal", 11, INK), ("Title", 20, INDIGO), ("Heading 1", 14, INDIGO),
        ("Subtitle", 10, SLATE), ("Header", 10, INDIGO), ("Footer", 9, SLATE),
    ):
        style = doc.styles[name]
        style.font.name = "Segoe UI"
        style.font.size = Pt(size)
        style.font.bold = name in {"Title", "Heading 1"}
        style.font.color.rgb = RGBColor.from_string(color)
        style.paragraph_format.space_before = Pt(10 if name == "Heading 1" else 0)
        style.paragraph_format.space_after = Pt(5)
        style.paragraph_format.line_spacing = 1.1
        style.paragraph_format.keep_with_next = name in {"Heading 1", "Title", "Subtitle"}
        for border in style.element.xpath("./w:pPr/w:pBdr"):
            border.getparent().remove(border)
    header = section.header.paragraphs[0]
    header.add_run("Сверка    ").bold = True
    header.add_run("Протокол разногласий" if protocol else "Отчёт о проверке договора")
    footer = section.footer.paragraphs[0]
    footer.add_run(f"Проверка № {report['id'][:8]}")
    tab = OxmlElement("w:ptab")
    for attribute, value in (("alignment", "right"), ("relativeTo", "margin"), ("leader", "none")):
        tab.set(qn("w:" + attribute), value)
    footer.add_run()._r.append(tab)
    footer.add_run("Страница ")
    page_number = OxmlElement("w:fldSimple")
    page_number.set(qn("w:instr"), "PAGE")
    footer._p.append(page_number)
    styles = {"title": "Title", "heading": "Heading 1", "meta": "Subtitle"}
    next_page = False
    for kind, label, value in _report_blocks(report, protocol):
        if kind == "break":
            next_page = True
            continue
        if kind == "grid":
            grid = doc.add_table(rows=0, cols=3)
            grid.autofit = False
            widths = (30, 65, 75) if protocol else (35, 91, 44)
            for column, width in zip(grid.columns, widths):
                column.width = Mm(width)
            for index, row_data in enumerate(value):
                row = grid.add_row()
                if not index:
                    row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
                for c, text, width in zip(row.cells, row_data, widths):
                    c.width = Mm(width)
                    fill = OxmlElement("w:shd")
                    fill.set(qn("w:fill"), INDIGO if not index else ("EFF3FA" if index % 2 else "FAFBFE"))
                    c._tc.get_or_add_tcPr().append(fill)
                    par = c.paragraphs[0]
                    par.paragraph_format.space_before = Pt(4)
                    par.paragraph_format.keep_with_next = not index
                    run = par.add_run(_clean(text))
                    run.font.size = Pt(9.5)
                    run.bold = not index
                    run.font.color.rgb = RGBColor.from_string(INK if index else "FFFFFF")
            continue
        paragraph = doc.add_paragraph(style=styles.get(kind, "Normal"))
        if kind == "evidence":
            paragraph.paragraph_format.keep_with_next = True
        if next_page:
            paragraph.paragraph_format.page_break_before = True
            next_page = False
        if label:
            paragraph.add_run(_clean(label) + "  ").bold = True
        paragraph.add_run(_clean(value))
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
