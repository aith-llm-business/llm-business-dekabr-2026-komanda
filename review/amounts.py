"""Разбор рублёвой цены. Словесное значение проверяется независимо от цифр."""

from decimal import Decimal
import re


_UNITS = {
    "ноль": 0, "один": 1, "одна": 1, "два": 2, "две": 2, "три": 3,
    "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
}
_TEENS = {word: 10 + i for i, word in enumerate(
    "десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать "
    "шестнадцать семнадцать восемнадцать девятнадцать".split()
)}
_TENS = {word: 10 * (i + 2) for i, word in enumerate(
    "двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split()
)}
_HUNDREDS = {word: 100 * (i + 1) for i, word in enumerate(
    "сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split()
)}
_SCALES = {
    name: scale
    for scale, names in (
        (10**3, "тысяча тысячи тысячу тысяч тыс"), (10**6, "миллион миллиона миллионов млн"),
        (10**9, "миллиард миллиарда миллиардов млрд"), (10**12, "триллион триллиона триллионов трлн"),
    )
    for name in names.split()
}
_WORDS = _UNITS | _TEENS | _TENS | _HUNDREDS | _SCALES
_RUBLE = re.compile(r"(?:\bруб(?:ль|ля|лей)?\b\.?|₽|\bru[br]\b)")
_DIGITS = re.compile(r"(?<![\d.,])(\d{1,3}(?: \d{3})+|\d{1,15})(?:[,.](\d{1,12}))?$")
_PARTIAL = re.compile(
    r"\b(?:около|примерно|аванс\w*|предоплат\w*|не более|не менее|не превыш\w*|"
    r"за (?:один |одну |каждый )?(?:день|месяц|час|смену|единицу|страницу)|"
    r"(?:первого|второго|отдельного|каждого) этапа|почасов\w*|помесячн\w*|"
    r"(?:день|дня|часа?|смен[аы]|месяца?) (?:работы|услуг\w*)|"
    r"(?:цен[ауы]|стоимость|тариф) (?:\w+ ){0,2}(?:одного|одной|каждого|каждой) (?!из сторон)\w+|"
    r"зависит от (?:фактическ\w* )?(?:затраченн\w* )?(?:времени|часов|объема|количества)|"
    r"ежемесячн\w*|поэтапн\w*|по ставке|штраф\w*|неустойк\w*|пени)\b"
)
_UNCLEAR = "Нельзя однозначно определить полную цену в рублях."
_MISMATCH = "Не удалось однозначно прочитать сумму прописью."
CONFLICTING_AMOUNT = "В пункте указаны разные значения одной и той же суммы."


def _spell_number(tokens: list[str]) -> int | None:
    """Числительные в именительном падеже с убывающими разрядами."""
    if not tokens:
        return None
    if tokens == ["ноль"]:
        return 0
    total = group = 0
    previous_scale, previous_place = 10**15, 1000
    for word in tokens:
        if word not in _WORDS or word == "ноль":
            return None
        value = _WORDS[word]
        if word in _SCALES:
            if value >= previous_scale or not group and total:
                return None
            total += (group or 1) * value
            group, previous_scale, previous_place = 0, value, 1000
            continue
        place = 100 if word in _HUNDREDS else 10 if word in _TENS else 1
        if place >= previous_place:
            return None
        previous_place = place
        group += value
    return total + group


def _written(text: str) -> int | None:
    return _spell_number(_RUBLE.sub("", text).strip().split())


def _suffix_value(prefix: str) -> Decimal | None:
    """Значение прямо перед валютой. Текст до суммы не участвует в арифметике."""
    words = prefix.split()
    if not words:
        return None
    scale = _SCALES.get(words[-1].rstrip("."), 1)
    numeric = " ".join(words[:-1]) if scale > 1 else prefix
    digits = _DIGITS.search(numeric)
    if digits:
        if re.search(r"\d\s+$", numeric[:digits.start()]):
            return None
        integer, fraction = digits.groups()
        # Дробь относится к единице записи. 2,035 млн = 2 035 000 рублей,
        # но в сумме после пересчёта недопустимы доли копейки.
        places = len(str(scale)) - 1
        if fraction and len(fraction.rstrip("0")) > places + 2:
            return None
        return Decimal(integer.replace(" ", "") + "." + (fraction or "0")) * scale
    start = len(words)
    while start and words[start - 1] in _WORDS:
        start -= 1
    if start and re.search(r"\d", words[start - 1]):
        return None
    value = _spell_number(words[start:])
    return None if value is None else Decimal(value)


def extract_amount(text: str) -> tuple[Decimal | None, str]:
    text = " ".join(text.lower().replace("ё", "е").split())
    # В одном пункте могут сначала перечислить статьи, затем назвать итог.
    # Не выбираем сумму произвольно из набора альтернатив или двух итогов.
    items = re.match(
        r"^(?:\d+(?:\.\d+)*[.)]?\s+)?в (?:цену|стоимость) (?:услуг |работ )?входят?\b"
        r"[^!?;]{1,400}?[.;]\s+((?:общая|итоговая|полная) (?:цена|стоимость)\b.*)$", text,
    )
    if items and not re.search(r"\b(?:или|либо|вариант\w*)\b", text):
        text = items[1]
    # Пояснение к полной сумме с выделением конкретной статьи затрат.
    parts = re.split(r"[,;]?\s+(?:в том числе|включая|из них|в т\. ч\.)\s+", text, maxsplit=1)
    if len(parts) == 2 and _RUBLE.search(parts[0]) and not re.search(
        r"\b(?:или|либо|вместо|дополнительно|сверх|альтернатив\w*)\b", parts[1]
    ):
        text = parts[0]
    if _PARTIAL.search(text) or re.search(r"евро|доллар|\busd\b|\beur\b|[€$]", text):
        return None, _UNCLEAR
    # Значение прописью может стоять до или после обозначения валюты.
    readings = []
    for group in re.findall(r"\(([^()]{1,230})\)", text):
        if not group.split() or group.split()[0] not in _WORDS and not re.match(r"\d", group):
            continue
        value = _written(group)
        if value is None and re.fullmatch(r"\d[\d ]*(?: руб\w*)?", group):
            value = int(_RUBLE.sub("", group).replace(" ", ""))
        if value is None:
            return None, _MISMATCH
        readings.append(value)
        text = text.replace("(" + group + ")", " ")
    currencies = list(_RUBLE.finditer(text))
    if len(currencies) != 1:
        return None, _UNCLEAR
    currency = currencies[0]
    prefix = text[:currency.start()].strip()
    if re.search(r"(?:^|[=\s])-\d|\bне (?:составляет|равн\w*|превышает)\b|\bне\s+\d", prefix):
        return None, _UNCLEAR
    amount = _suffix_value(prefix)
    if amount is None:
        return None, _UNCLEAR
    if any(value != int(amount) for value in readings):
        return None, CONFLICTING_AMOUNT
    suffix = text[currency.end():].strip()
    copecks = re.match(r"(\d{1,2})\s*коп(?:ейк[аиу]|еек)?\b", suffix)
    if copecks:
        fraction = Decimal(copecks[1]) / 100
        if "," in prefix[-3:] or "." in prefix[-3:]:
            if fraction != amount % 1:
                return None, CONFLICTING_AMOUNT
        else:
            amount += fraction
    elif re.search(r"\bкоп(?:ейк[аиу]|еек)?\b", suffix):
        return None, _UNCLEAR
    return amount, ""
