"""Предложения сотрудника, привязанные к проверенной редакции договора."""
from collections import defaultdict
from datetime import datetime, timezone
from io import BytesIO
import re

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from .classification import kind_of
from .documents import _clean, _finding_labels, _is_addition
from .engine import _after_act, _extract_number, _is_numeric_clause
from .retrieval import clauses

_PREFIX = re.compile(r"^(?:п\.\s*)?(\d+(?:\.\d+)*)[.)]?\s+", re.I)
_NUMBERS = {"amount": "amount", "payment": "payment_days", "acceptance": "acceptance_days"}
# Сомнительную редакцию показываем в примечании. Шаблон списка действий не
# должен превратиться в распоряжение в теле договора даже после нажатия «Принять».
_STATEMENT = re.compile(
    r"^(?:(?:общая |полная )?(?:стоимость|цена|сумма|оплата)|срок|результат|стороны|каждая из сторон|"
    r"ни одна из сторон|ни заказчик|изменение|пересмотр|одностороннее изменение|акт|заказчик|исполнитель|"
    r"приёмка|приемка|услуги|информация|сведения|конфиденциальность|расч[её]ты|вознаграждение)\b"
    r".{0,180}\b(?:составля\w*|равн\w*|допуска\w*|запрещ\w*|оплачива\w*|обязу\w*|обязан\w*|"
    r"подписыва\w*|оформля\w*|производ\w*|перечисля\w*|вносит|выплачива\w*|осуществля\w*|"
    r"принима\w*|сохраня\w*|вправе|может|могут|устанавлива\w*|подлеж\w*|проверя\w*)\b", re.I
)
_GUIDANCE = re.compile(
    r"(?:[!?;\n\r]|\.\s+\w|\b(?:уточни\w*|сверить|сверьте|проверить|проверьте|запроси\w*|"
    r"передайте|предложить|согласуйте|исправ\w*|замен\w*|добав\w*|следует|нужно|требуется|"
    r"подтвердите|укажите|включите|рекоменду\w*)\b)", re.I
)
_OTHER_TERMS = re.compile(
    r"[;!?]|\.\s+\w|\b(?:однако|кроме того|при этом|а также|за исключением|при условии|если|"
    r"при отсутствии|в случае|иначе|вместе с тем|за вычетом|включая|с уч[её]том|НДС|в том числе|"
    r"и (?:подписыв|прин[ия]|утвержд|обязу|вправе|предоставл|направл)\w*)\b", re.I
)


def _number(text):
    match = _PREFIX.match(text.strip())
    return match[1] if match else None


def _body(text):
    return _PREFIX.sub("", text.strip(), count=1)


def _exact(text):
    return " ".join(_body(text).split())


def _request(finding):
    return (finding.get("edited_suggestion") or finding["suggestion"]).strip()


def _ready(finding):
    proposed = _body(_request(finding))
    return (kind_of(finding) not in {"clarify", "conflict"} and finding.get("severity") != "clarify"
            and proposed.endswith(".")
            and not _GUIDANCE.search(proposed) and bool(_STATEMENT.match(proposed)))


def _numeric_result(item, row, active, original):
    """Только для штатной числовой правки, если её цель осталась той же."""
    code = item["code"]
    field = _NUMBERS.get(code)
    if not field or item.get("edited_suggestion") or not item["source"].startswith("Параметры сделки"):
        return None
    target = original["deal"][field]
    if str(target) != item["source_quote"] or not _is_numeric_clause(code, row.normalized):
        return None
    requested, _ = _extract_number(code, _request(item).lower().replace("ё", "е"))
    actual, _ = _extract_number(code, row.normalized)
    old, _ = _extract_number(code, item["quote"].lower().replace("ё", "е"))
    if requested != target or actual is None or old is None:
        return None
    if actual == target:
        if code == "payment" and not _after_act(row.normalized):
            return "partial", "Срок изменён, но отсчёт после подписания акта не подтверждён."
        if not active:
            return "applied", "Число соответствует ранее принятой правке. Сверьте остальные условия пункта."
    elif min(old, target) < actual < max(old, target):
        return "partial", "Значение изменено в нужную сторону, но отличается от согласованного."
    return None


def follow_up(previous, current):
    """Сопоставить предложения с оригиналом и новой редакцией, без изменения решения."""
    before, after = previous["inputs"], current["inputs"]
    old_rows, new_rows = clauses(before["contract"]), clauses(after["contract"])
    requirements_changed = any(before.get(key) != after.get(key) for key in ("template", "policy", "deal", "options"))
    active = {item["code"]: item for item in current["findings"]}
    results = []
    for item in previous["findings"]:
        if item["status"] != "accepted":
            continue
        code, target = item["code"], _request(item)
        old = "" if _is_addition(item) else item["quote"]
        number = _number(old)
        same_place = [r for r in new_rows if number and _number(r.text) == number]
        same_words = [r for r in new_rows if old and _exact(r.text) == _exact(old)]
        prescribed = [r for r in new_rows if _exact(r.text) == _exact(target)]
        current_item = active.get(code)
        attributed = ([r for r in new_rows if r.text == current_item["quote"]]
                      if current_item and not _is_addition(current_item) else [])
        already = any(_exact(r.text) == _exact(target) for r in old_rows)
        row = next((rows[0] for rows in (same_words, prescribed, attributed, same_place) if len(rows) == 1), None)
        status, reason = "check", "Совпадение с предложенной редакцией не подтверждено. Сверьте текст вручную."
        if same_words and not prescribed and len(same_words) == 1:
            status, reason = "unchanged", "В договоре осталась исходная формулировка."
        elif before["contract"] == after["contract"]:
            status, reason = "unchanged", "Текст договора не изменился."
        elif requirements_changed:
            reason = "Изменились источники требований. Сверьте правку с действующими условиями."
        elif not _ready(item):
            reason = "Сотрудник принял замечание для уточнения. Подтвердите результат проверки."
        elif already or len(prescribed) > 1 or len(same_place) > 1 or same_words:
            reason = "Есть повторяющиеся условия или исходная формулировка. Проверьте все упоминания."
        elif len(prescribed) == 1 and code not in active:
            status, reason = "applied", "В новой версии найдена предложенная формулировка."
        elif row and same_place == [row]:
            status, reason = _numeric_result(item, row, code in active, before) or (status, reason)
        if code in active and status == "check":
            reason += " Повторная проверка также выявила замечание."
        results.append(dict(code=code, title=item["title"], status=status, reason=reason,
                            requested=target, before=old, after=row.text if row else "",
                            location=row.location if row else ""))
    return results


def _anchor(lines, item):
    quote = item["quote"].strip()
    hits = [i for i, line in enumerate(lines) if quote and quote in line]
    if len(hits) == 1:
        return hits[0]
    # Если пункта нет, оставляем просьбу рядом с заголовком раздела или документа.
    location = item["location"].removeprefix("Раздел ").strip()
    return next((i for i, line in enumerate(lines) if line.strip() == location),
                next((i for i, line in enumerate(lines) if line.strip()), 0))


def _replacement(lines, index, item):
    if _is_addition(item):
        return None
    line = lines[index]
    quote = item["quote"].strip()
    number = _number(quote)
    request = _request(item)
    if not number or quote != line.strip() or item["location"] != f"п. {number}":
        return None
    if _number(request) not in (number, None) or not _ready(item):
        return None
    if sum(_number(text) == number for text in lines) != 1:
        return None
    # Несколько предложений или перечисление в одном абзаце могут включать
    # отдельную договорённость, которой нет в предложенной замене.
    if _OTHER_TERMS.search(_body(quote)):
        return None
    if _exact(request) == _exact(quote) or "\t" in line or "\t" in request:
        return None
    return _body(request)


def _comment(item):
    heading = " · ".join(filter(None, (item["location"], _finding_labels(item))))
    action = "Добавить отдельное условие.\n" if _is_addition(item) else ""
    return f"{heading}\n{action}{_request(item)}"


def _revision(paragraph, kind, value, number, at):
    change = OxmlElement(f"w:{kind}")
    for name, content in (("id", str(number)), ("author", "Сверка"), ("date", at)):
        change.set(qn("w:" + name), content)
    run = OxmlElement("w:r")
    text = OxmlElement("w:delText" if kind == "del" else "w:t")
    text.set(qn("xml:space"), "preserve")
    text.text = _clean(value)
    run.append(text)
    change.append(run)
    paragraph._p.append(change)


def tracked_docx(report):
    """Собрать новый документ из текста. Исходный файл и личные заметки не переносятся."""
    document = Document()
    document.core_properties.author = "Сверка"
    document.core_properties.title = "Договор с предложенными правками"
    document.settings.element.insert_element_before(
        OxmlElement("w:trackRevisions"), "w:defaultTabStop", "w:characterSpacingControl", "w:compat"
    )
    section = document.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin, section.right_margin = Mm(25), Mm(20)
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(12)
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(5)
    footer = section.footer.paragraphs[0]
    footer.add_run("Проект для согласования   ·   Сверка    /    ").font.color.rgb = RGBColor.from_string("62718F")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    lines = report["inputs"]["contract"].split("\n")
    anchored = defaultdict(list)
    for item in report["findings"]:
        anchored[_anchor(lines, item)].append(item)
    at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    for index, raw in enumerate(lines):
        line = _clean(raw.rstrip("\r"))
        paragraph = document.add_paragraph()
        at_line = anchored.get(index, ())
        proposals = [f for f in at_line if f["status"] == "accepted"]
        new = _replacement(lines, index, proposals[0]) if proposals and len(at_line) == 1 else None
        if new:
            body = _body(line)
            start = line.index(body)
            paragraph.add_run(line[:start])
            _revision(paragraph, "del", body, 2 * index, at)
            _revision(paragraph, "ins", new, 2 * index + 1, at)
            paragraph.add_run(line[start + len(body):])
        else:
            run = paragraph.add_run(line)
            if index == 0 and len(line) < 120 and not _number(line):
                run.bold, run.font.size = True, Pt(15)
                paragraph.paragraph_format.keep_with_next = True
            if proposals:
                comments = [_comment(item) for item in proposals]
                document.add_comment(run, text=_clean("\n\n".join(comments)), author="Сверка", initials="СВ")
    output = BytesIO()
    document.save(output)
    return output.getvalue()
