"""Предпросмотр замены реквизитов. Выполняется локально без сохранения исходника."""

import re
from collections import Counter

from flask import abort, g, jsonify, request

from .documents import MAX_CHARS
from .validation import _inputs, _object, _text

FIELDS = {"title": ("Название", 180), "contract": ("Договор", MAX_CHARS),
          "template": ("Шаблон", MAX_CHARS), "policy": ("Регламент", MAX_CHARS)}
SPACE = r"[ \t\u00a0\u202f]"
SEP = r"[ \t\u00a0\u202f-]"
LETTER = r"A-Za-zА-Яа-яЁё"
LABEL_GAP = r"[ \t\r\n\u00a0\u202f:№#-]*"
MAX_TERMS = 24


def _labelled(label, number):
    return rf"(?<!\w)(?:{label})(?!\w){LABEL_GAP}(?P<value>{number})(?!\w)"


PHONE_BODY = rf"(?:\([0-9]{{3}}\)|[0-9]{{3}}){SEP}*[0-9]{{3}}{SEP}*[0-9]{{2}}{SEP}*[0-9]{{2}}"
PHONE_SEPARATED = rf"[0-9]{{3}}{SEP}+[0-9]{{3}}{SEP}+[0-9]{{2}}{SEP}+[0-9]{{2}}"
PHONE_LABEL = r"телефон(?:а)?|тел\.?|моб\.?|факс"
PASSPORT_LABEL = r"паспорт(?:а)?(?:[ \t]+(?:гражданина[ \t]+)?РФ)?|серия[ \t]+и[ \t]+номер[ \t]+паспорта"
PASSPORT_VALUE = rf"[0-9]{{2}}{SEP}*[0-9]{{2}}(?:{SEP}|,)*(?:(?:номер|№){LABEL_GAP})?[0-9]{{6}}"
ACCOUNT_LABEL = (
    r"(?:расч[её]тн\w*|корреспондентск\w*|банковск\w*|лицев\w*)[ \t]+сч[её]т(?:а)?"
    r"|расч\.?[ \t]+сч[её]т(?:а)?|корр\.?[ \t]+сч[её]т(?:а)?"
    r"|[ркл]/[сc]|[ркл]/сч"
)
PATTERNS = {
    "email": ("почта", (
        rf"(?<![\w.%+'-])(?P<value>[{LETTER}0-9._%+'-]{{1,64}}@"
        rf"(?:[{LETTER}0-9-]{{1,63}}\.){{1,10}}[{LETTER}]{{2,63}})(?![\w-])",
    )),
    "phone": ("телефон", (
        _labelled(PHONE_LABEL, rf"(?:\+?[78]{SEP}*)?{PHONE_BODY}"),
        # Без подписи обычную последовательность цифр не считаем телефоном.
        rf"(?<![\w+])(?P<value>\+7{SEP}*{PHONE_BODY}|8{SPACE}*\([0-9]{{3}}\)"
        rf"{SEP}*[0-9]{{3}}{SEP}*[0-9]{{2}}{SEP}*[0-9]{{2}}|8-{PHONE_BODY}|8{SPACE}+{PHONE_SEPARATED})(?!\w)",
    )),
    "inn": ("ИНН", (_labelled("ИНН", r"[0-9]{12}|[0-9]{10}"),)),
    "snils": ("СНИЛС", (
        _labelled("СНИЛС", r"[0-9]{11}"),
        rf"(?<!\w)(?P<value>[0-9]{{3}}-[0-9]{{3}}-[0-9]{{3}}{SEP}+[0-9]{{2}})(?!\w)",
    )),
    "passport": ("паспорт", (_labelled(PASSPORT_LABEL, rf"(?:серия{LABEL_GAP})?{PASSPORT_VALUE}"),)),
    "ogrn": ("ОГРН", (_labelled(r"ОГРНИП|ОГРН", r"[0-9]{15}|[0-9]{13}"),)),
    "kpp": ("КПП", (_labelled("КПП", r"[0-9]{9}"),)),
    "bic": ("БИК", (_labelled("БИК", r"[0-9]{9}"),)),
    "account": ("счёт", (_labelled(ACCOUNT_LABEL, r"[0-9]{20}"),)),
}
PATTERNS = {kind: (label, tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns))
            for kind, (label, patterns) in PATTERNS.items()}
MARKERS = re.compile(r"\[(?:" + "|".join(re.escape(label) for label, _ in PATTERNS.values())
                     + r"|скрыто) [А-Я]+\]")


def _identity(kind, value):
    if kind == "email":
        return value.casefold()
    if kind == "manual":
        return " ".join(value.casefold().split())
    digits = re.sub(r"[^0-9]", "", value)
    if kind == "phone":
        return digits[-10:]
    return digits


def _letters(index):
    sequence = "АБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЭЮЯ"
    suffix = ""
    while index:
        index, rest = divmod(index - 1, len(sequence))
        suffix = sequence[rest] + suffix
    return suffix


def _terms(terms):
    if not isinstance(terms, list) or len(terms) > MAX_TERMS:
        abort(400, f"Укажите до {MAX_TERMS} фраз для скрытия.")
    result = {}
    for value in terms:
        term = _text(value, "Фраза для скрытия", 180)
        if len(" ".join(term.split())) < 3 or not any(character.isalnum() for character in term):
            abort(400, "Введите фразы для скрытия длиной от трёх символов.")
        pattern = r"(?<!\w)" + r"\s+".join(map(re.escape, term.split())) + r"(?!\w)"
        result.setdefault(_identity("manual", term), re.compile(pattern, re.IGNORECASE))
    return result.values()


def _spans(text, manual):
    candidates = []
    for kind, (_, patterns) in PATTERNS.items():
        for pattern in patterns:
            for match in pattern.finditer(text):
                start, end = match.span("value")
                candidates.append((start, end, kind))
    for pattern in manual:
        candidates.extend((*match.span(), "manual") for match in pattern.finditer(text))
    # Не превращаем даже вручную уже подготовленные метки в новые.
    protected = iter(MARKERS.finditer(text))
    marker = next(protected, None)
    cursor = 0
    for start, end, kind in sorted(candidates, key=lambda span: (span[0], -span[1], span[2] == "manual")):
        if start < cursor:
            continue
        while marker is not None and marker.end() <= start:
            marker = next(protected, None)
        if marker is not None and marker.start() < end:
            continue
        cursor = end
        yield start, end, kind


def preview(inputs, terms):
    """Проверить поля и построить независимый вариант без таблицы обратной подстановки."""
    source = _inputs(inputs, draft=True)
    manual = _terms(terms)
    # Не переиспользуем уже встречающиеся во входе метки.
    used = {marker.group() for field in FIELDS for marker in MARKERS.finditer(source[field])}
    replacements = {}
    next_index = Counter()
    counts = dict.fromkeys((*PATTERNS, "manual"), 0)
    result = {**source, "deal": dict(source["deal"])}

    for field, (description, limit) in FIELDS.items():
        content = source[field]
        parts = []
        cursor = 0
        for start, end, kind in _spans(content, manual):
            key = kind, _identity(kind, content[start:end])
            if key not in replacements:
                label = PATTERNS[kind][0] if kind in PATTERNS else "скрыто"
                while True:
                    next_index[kind] += 1
                    replacement = f"[{label} {_letters(next_index[kind])}]"
                    if replacement not in used:
                        replacements[key] = replacement
                        used.add(replacement)
                        break
            parts.extend((content[cursor:start], replacements[key]))
            cursor = end
            counts[kind] += 1
        parts.append(content[cursor:])
        updated = "".join(parts)
        _text(updated, description, limit, required=False)
        result[field] = updated

    return {"inputs": result, "counts": counts, "total": sum(counts.values())}


def install(app):
    @app.post("/api/privacy/redact")
    def redact_preview():
        if not g.get("user"):
            abort(401, "Войдите в учётную запись.")
        data = request.get_json()
        keys = {"inputs", "terms"} if isinstance(data, dict) and "terms" in data else {"inputs"}
        body = _object(data, keys)
        response = jsonify(preview(body["inputs"], body.get("terms", [])))
        response.headers["Cache-Control"] = "no-store"
        return response
