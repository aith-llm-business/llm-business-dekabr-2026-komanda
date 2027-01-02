"""Предварительный разбор комплекта в памяти. Не создаёт проверку и не вызывает модель."""
import re
from flask import abort, g, jsonify, request

from . import accounts, documents, policies, scope
from .validation import _object, _text

_NAMES = {"contract": "Договор", "template": "Шаблон", "policy": "Регламент"}
_DOCUMENT = r"(приложени(?:ем|[еяюий])|спецификаци(?:ей|[яиюе])|дополнительн\w*\s+соглашени(?:ем|[еяюий]))"
_REFERENCE = re.compile(
    r"\b" + _DOCUMENT + r"\s*(?:№|n(?:o|°)?\.?)?\s*(\d{1,5}(?:[.-]\d{1,4})*)(?!\w)", re.I)
_UNNUMBERED = re.compile(r"\b(?:в|согласно|по|из)\s+(?:отдельн\w*\s+)?" + _DOCUMENT + r"\b", re.I)
_START = re.compile(
    r"\b(?:оплат\w*|оплачива\w*|расчет\w*|платеж\w*)\b[^.!?;\n]{0,160}"
    r"\b(?:после|со? (?:дня|даты|момента)|от даты) "
    r"((?:завершения )?приемки|получения счета|выставления счета|получения результата)\b")


def _normal(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def _key(match):
    word = match[1].lower()
    name = "Приложение" if word.startswith("прилож") else (
        "Спецификация" if word.startswith("специф") else "Дополнительное соглашение")
    return f"{name} № {match[2]}"


def reference_keys(line):
    """Нормализованные имена приложений, найденные в строке договора."""
    return [_key(match) for match in _REFERENCE.finditer(line)]


def references(text):
    """Ищем пронумерованные отсылки. Заголовок с телом — лишь признак наличия."""
    refs, sections = {}, set()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        for match in _REFERENCE.finditer(line):
            key = _key(match)
            refs[key] = None
            if (not line[:match.start()].strip("# \t") and
                    re.fullmatch(r"(?:приложение|спецификация|дополнительное\s+соглашение)", match[1], re.I)
                    and re.match(r"^(?:\s*(?:$|[.:«—–-]|\bк\b))", line[match.end():], re.I)
                    and index+1 < len(lines) and not _REFERENCE.match(lines[index+1])
                    and any(c.isalpha() for c in lines[index+1])):
                sections.add(key)
    return [key for key in refs if key not in sections]


def inspect(data, stale=()):
    notes = []
    def add(field, code, message):
        notes.append(dict(field=field, code=code, message=message))

    seen = {}
    for key, name in _NAMES.items():
        if not data[key].strip():
            continue
        normal = _normal(data[key])
        if not any(char.isalpha() for char in normal):
            add(key, "unreadable", "Текст не содержит букв. Проверьте распознавание документа.")
        if normal in seen:
            add(key, "duplicate", f"Поля «{seen[normal]}» и «{name}» содержат один и тот же текст.")
        seen[normal] = name
        if name.lower() in stale:
            add(key, "edition", f"{name} совпадает с неактивной редакцией в библиотеке. Сверьте дату действия.")
        if scope.has_model_directive(data[key]):
            add(key, "directive", f"{name} содержит фразу, похожую на команду для ИИ. Сервис применит только правила.")

    refs = references(data["contract"])
    if refs:
        shown = ", ".join(refs[:4]) + (f" и ещё {len(refs)-4}" if len(refs)>4 else "")
        add("contract", "references", shown + ". Не удалось найти заголовок с текстом раздела. "
            "Проверьте, все ли приложения включены в текст договора.")
    text = _normal(data["contract"])
    event = _START.search(text)
    if event:
        add("deal", "payment_start", "В договоре срок оплаты может начинаться с другого события. "
            "В карточке он отсчитывается от подписания акта. Сверьте точку отсчёта до проверки.")
    # Номер может быть уже сопоставлен с заголовком. Это всё равно номер,
    # а другая отсылка в этом же договоре может быть без номера.
    if any(not _REFERENCE.match(text, ref.start(1)) for ref in _UNNUMBERED.finditer(text)):
        add("contract", "unnumbered", "Есть ссылка на отдельный документ без распознанного номера. Проверьте комплектность.")
    return notes


def install(app, store):
    @app.post("/api/intake-check")
    def intake_check():
        values = _object(request.get_json(), set(_NAMES))
        data = {field: _text(values[field], name, documents.MAX_CHARS, required=field == "contract" or values[field] != "") for field, name in _NAMES.items()}
        with store.connect() as db:
            actor = g.user["id"]
            if accounts.require_user(db)["id"] != actor:
                abort(401)
            stale = policies._stale(db, actor, data, policies.today())
        return jsonify(checks=inspect(data, stale))
