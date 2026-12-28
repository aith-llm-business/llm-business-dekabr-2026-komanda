"""Сверка шести условий договора с параметрами сделки и внутренними документами."""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from .amounts import extract_amount
from .retrieval import Clause, clauses as _clauses, Retriever, LABELS


def _missing_location(text: str, code: str) -> str:
    subject = {
        "payment": "оплат|расчет", "amount": "стоимост|цен", "price_change": "стоимост|цен",
        "acceptance": "приемк|сдач", "act": "приемк|сдач", "confidentiality": "конфиденц|тайн",
    }[code]
    for row in text.splitlines():
        heading = re.match(r"^\s*(\d+)[.)]\s+([^.!?;]{2,65})$", row.strip())
        if heading and re.search(subject, heading[2].lower().replace("ё", "е")):
            return f"Раздел {heading[1]}. {heading[2]}"
    return "Весь договор"


def _hint(rows: list[Clause], hints: dict, code: str) -> Optional[Clause]:
    # Предложение модели служит только указателем. Извлекаем данные из самого договора.
    quote = hints.get(code)
    if not isinstance(quote, str) or len(quote.strip()) < 12:
        return None
    matches = [row for row in rows if quote.strip() in row.text]
    return matches[0] if len(matches) == 1 else None


def _finding(data, code, severity, title, row, source, source_quote, reason, suggestion):
    return {
        "code": code, "severity": severity, "title": title,
        "quote": row.text if row else "",
        "location": row.location if row else _missing_location(data["contract"], code),
        "source": source, "source_quote": source_quote,
        "reason": reason, "suggestion": suggestion,
    }


# Числительные в простых сроках и в записи «30 (тридцать) календарных дней».
_NUMBERS = {
    "один": 1, "одного": 1, "два": 2, "двух": 2, "три": 3, "трех": 3,
    "четыре": 4, "четырех": 4, "пять": 5, "пяти": 5, "шесть": 6, "шести": 6,
    "семь": 7, "семи": 7, "восемь": 8, "восьми": 8, "девять": 9, "девяти": 9,
    "десять": 10, "десяти": 10, "одиннадцать": 11, "одиннадцати": 11,
    "двенадцать": 12, "двенадцати": 12, "тринадцать": 13, "тринадцати": 13,
    "четырнадцать": 14, "четырнадцати": 14, "пятнадцать": 15, "пятнадцати": 15,
    "шестнадцать": 16, "шестнадцати": 16, "семнадцать": 17, "семнадцати": 17,
    "восемнадцать": 18, "восемнадцати": 18, "девятнадцать": 19, "девятнадцати": 19,
    "двадцать": 20, "двадцати": 20, "тридцать": 30, "тридцати": 30,
    "сорок": 40, "сорока": 40, "пятьдесят": 50, "пятидесяти": 50,
    "шестьдесят": 60, "шестидесяти": 60, "девяносто": 90, "девяноста": 90,
}
_WORD = "(?:" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + ")"
_DAY = re.compile(
    rf"(?<![\w.,])(?P<number>\d{{1,5}}|{_WORD}(?:\s+{_WORD})?)"
    rf"(?:\s*\((?P<words>{_WORD}(?:\s+{_WORD})?)\))?"
    r"\s*(?P<unit>календарн\w*|рабоч\w*|банковск\w*)?\s*(?:день|дня|дней|дн\.?|суток|сутки)\b"
)
_AMOUNT_WORDS = (
    r"\b(?:стоимост|цен[аыуеой]|вознагражден|сумм[ауы]\s+(?:договора|сделки)|плата за услуги|"
    r"гонорар|итого к оплате|за (?:весь (?:объем|комплекс|пакет|перечень|спектр) |все )?(?:услуг|работ)\w*.{0,85}(?:уплач|платит|оплач|выплач|перечисл|вносит))"
)
_PAYMENT_WORDS = (
    r"оплат|оплач|платеж|перечисл|выплат|рассчитыва\w* с исполнител|плату за услуг|погаш\w*.{0,30}(?:долг|задолжен)|"
    r"(?:окончательн\w+ |срок |взаимо)расчет[аыу]?\b|"
    r"\bрасчет[аыу]?\s+(?:производ|осуществ|за услуг|за работ|с исполнител|по договор)|денежн\w* перевод|"
    r"(?:деньги|средств|вознагражден).{0,50}(?:зачисл|поступ|перевод)|"
    r"(?:поступ|зачисл).{0,45}(?:счет|средств|вознагражден)"
)
_ACT = re.compile(r"\bакт(?:а|ом|у|е|ы|ов)?\b")


def _other_act(text: str) -> bool:
    """Различать подтверждение услуги и оформление других событий."""
    if not _ACT.search(text):
        return False
    if re.search(r"акт\w* (?:приемки |сдачи[- ]приемки )?(?:оказанных |выполненных )?(?:услуг|работ)\b", text):
        return False
    return bool(re.search(
        r"инвентаризац|сверк[аиу]|дефект|неисправност|поломк|недостач|списани|"
        r"оборудовани|ключ[аией]|носител|имуществ|передач\w* (?:доступа|документ|архив)|"
        r"состояни\w* (?:помещен|здани|объект|офис)|передач\w* (?:пропуск|помещен|квартир|товар)|"
        r"акт\w* (?:осмотра|обследования|допуска|о выявлен|разногласий|проверки техники)|"
        r"возврат\w* (?:материал|документ|техник)|авари[ияю]", text,
    ))

_ACCEPT_WORDS = (
    r"приемк|принять|принимает|мотивированн\w+ отказ|подпис\w*\s+акт|"
    r"(?:провер[як]|утвержд|одобр)\w*.{0,55}(?:результат|работ|отчет|документ|услуг)|"
    r"(?:заказчик|результат|отчет).{0,40}(?:проверя|проверк)|"
    r"\bпроверить\b[^.;!?]{0,50}\bзаказчик\b|\bпроверку\b[^.;!?]{0,45}\bотводит|"
    r"\bсрок проверки\b[^.;!?]{0,65}(?:получен|заказчик)|"
    r"\b(?:на |срок )проверк[уи]\b[^.;!?]{0,50}\bзаказчик(?:ом|у)?\b"
)
_NUMERIC = {
    "payment": ("payment_days", "Срок оплаты", "high"),
    "amount": ("amount", "Стоимость услуг", "high"),
    "acceptance": ("acceptance_days", "Срок приёмки", "medium"),
}


def _as_days(value: str) -> int:
    if value.isdigit():
        return int(value)
    words = [_NUMBERS[word] for word in value.split()]
    return sum(words) if len(words) == 1 or (words[0] >= 20 and words[1] < 10) else -1


def _is_numeric_clause(code: str, text: str) -> bool:
    if code == "amount":
        return bool(re.search(_AMOUNT_WORDS, text) and re.search(
            r"\b(?:руб(?:ль|ля|лей)?|rur|rub|тыс|млн|евро|доллар\w*|eur|usd)\b|[₽€$]|у\.е\.", text
        ))
    if not re.search(r"\b(?:дн\w*|день|сут\w*|недел\w*|месяц\w*)\b", text):
        return False
    if code == "acceptance" and re.search(
        r"(?:хранит|хранени\w*|гаранти\w*|действия договора)[^.;!?]{0,85}"
        r"(?:после|с (?:даты|момента)|со дня) (?:окончания )?приемки", text,
    ):
        return False
    if _other_act(text) and code == "acceptance":
        return False
    if code == "payment":
        return bool(re.search(_PAYMENT_WORDS, text))
    return bool(re.search(_ACCEPT_WORDS, text) and not re.search(_PAYMENT_WORDS, text))


def _extract_number(code: str, text: str) -> tuple[Optional[Decimal], str]:
    if re.search(r"\d\s*(?:[–—/-]|или|либо|до)\s*\d|\bот\s+\d+.{0,30}\bдо\s+\d|в зависимости", text):
        return None, "В пункте указан диапазон или несколько вариантов."
    if code == "amount":
        if re.search(
            r"\b(?:предварительн|ориентировочн|планов|оценочн)\w*\s+(?:бюджет|цен|стоимост|сумм)|"
            r"(?:цен[ау]|стоимость|бюджет)[^.;!?]{0,40}(?:будет согласован|согласуют позднее|предварительн)",
            text,
        ):
            return None, "В пункте указан предварительный размер оплаты. Подтвердите окончательную цену."
        return extract_amount(text)
    days = list(_DAY.finditer(text))
    if len(days) != 1:
        return None, "Не удалось выделить один срок в днях."
    day = days[0]
    value = _as_days(day["number"])
    if value < 0 or day["words"] and value != _as_days(day["words"]):
        return None, "Срок цифрами и прописью различается или записан неоднозначно."
    if re.search(r"\b(?:не менее|не ранее|минимум|приблизительно|ориентировочно|около)\b", text):
        return None, "В пункте указан приблизительный срок или только нижняя граница."
    if not day["unit"] or not day["unit"].startswith("календарн"):
        return None, "Для сравнения нужны календарные дни. Единица в договоре отличается или пропущена."
    return Decimal(value), ""


def _display(value: Decimal, code: str) -> str:
    if code == "amount":
        numeric = f"{value:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00")
        return f"{numeric} ₽"
    days = int(value)
    if days % 10 == 1 and days % 100 != 11:
        unit = "календарный день"
    elif days % 10 in (2, 3, 4) and days % 100 not in (12, 13, 14):
        unit = "календарных дня"
    else:
        unit = "календарных дней"
    return f"{days} {unit}"


def _after_act(text: str) -> bool:
    """Одного слова «акт» недостаточно для проверки начала срока оплаты."""
    return not _other_act(text) and bool(re.search(
        r"\b(?:после|со? (?:дня|даты|момента))\s+"
        r"(?:подписания|оформления)\s+(?:\w+\s+){0,4}акта\b", text,
    ))


def _numeric_finding(data, code, rows, references, hint):
    field, title, severity = _NUMERIC[code]
    target = data["deal"].get(field)
    source = f"Параметры сделки · {title.lower()}"
    if code == "payment":
        source += " после подписания акта, в календарных днях"
    else:
        source += ", ₽" if code == "amount" else ", в календарных днях"
    candidates = [row for row in rows if _is_numeric_clause(code, row.normalized)]
    if not candidates and hint:
        # Для перефразированного условия модель выбирает пункт. Чужой срок
        # (например, срок действия договора) по одному указателю не принимаем.
        pattern = {
            "payment": r"денежн|оплат|средств|банк|счет|кредитов|перевод|вознагражден|поступ",
            "amount": r"обойд|затрат|итого|выплат|бюджет|итог|уплат|сумм|выплач|стоимост|весь объем",
            "acceptance": r"результат|замечан|отчет|возражен|утвержд|подпис|рассмотр|проверк|проверить",
        }[code]
        unrelated = code == "acceptance" and (
            re.search(_PAYMENT_WORDS, hint.normalized) or _other_act(hint.normalized)
        )
        if code == "amount" and re.search(
            r"\b(?:аренд\w*|неустойк\w*|штраф\w*|убыт\w*|депозит\w*|пен[ия]\w*|смет[аыеу])\b", hint.normalized,
        ):
            unrelated = True
        if code == "acceptance" and re.search(r"срок хранения|хранит|гарантийн", hint.normalized):
            unrelated = True
        if not unrelated and re.search(pattern, hint.normalized):
            candidates.append(hint)
    row = candidates[0] if candidates else None

    def question(reason, suggestion, evidence=row):
        return _finding(data, code, "clarify", f"{title} · нужно уточнить", evidence, source,
                        "" if target is None else str(target), reason, suggestion)

    if type(target) is not int or target < 0:
        return question("Отсутствует однозначное значение в параметрах сделки.",
                        "Сверьте карточку сделки и внесите согласованное значение.")
    expected = _display(Decimal(target), code)
    for name, reference in references:
        if _is_numeric_clause(code, reference.normalized):
            limit, _ = _extract_number(code, reference.normalized)
            if limit is not None and limit != target:
                return _finding(data, code, "clarify", f"{title} · источники расходятся", row,
                                f"{name} · {reference.location}", reference.text,
                                f"В параметрах сделки указано {expected}. Условие источника отличается.",
                                "Уточните применимую редакцию и допустимость отклонения.")
    if not row:
        return question("В тексте не удалось найти однозначное условие для сравнения.",
                        f"Уточните, где в договоре зафиксировано значение {expected}.")
    measurements = []
    for candidate in candidates:
        value, error = _extract_number(code, candidate.normalized)
        if error:
            return question(error, f"Проверьте формулировку по карточке сделки ({expected}).", candidate)
        measurements.append(value)
    if len(set(measurements)) > 1:
        distinct = {}
        for candidate, value in zip(candidates, measurements, strict=True):
            distinct.setdefault(value, candidate.location)
        positions = ", ".join(list(distinct.values())[:4])
        return question(f"Условия в договоре расходятся ({positions}).",
                        f"Согласуйте одно значение с учётом карточки сделки ({expected}).")
    actual = measurements[0]
    if actual != target:
        correction = {
            "payment": f"Срок оплаты услуг составляет {expected} со дня подписания акта.",
            "acceptance": f"Срок приёмки результата составляет {expected}.",
            "amount": f"Общая стоимость услуг составляет {expected}.",
        }[code]
        reason = f"В проекте — {_display(actual, code)}, по сделке — {expected}."
        if code == "payment" and any(not _after_act(item.normalized) for item in candidates):
            reason += " Также проверьте начало срока. По сделке срок отсчитывается от подписания акта."
        return _finding(data, code, severity, f"{title} отличается", row, source, str(target), reason, correction)
    if code == "acceptance":
        # Если источник прямо устанавливает точку отсчёта, проверяем и её,
        # сохраняя адрес требования для сотрудника.
        origin = next(((name, ref) for name, ref in references
                       if re.search(r"(?:проверк|приемк)[^.;!?]{0,55}отсчитыва\w* от получения", ref.normalized)), None)
        if origin:
            name, ref = origin
            for candidate in candidates:
                if not re.search(r"получ|переда|предоставления|поступлен", candidate.normalized):
                    return _finding(data, code, "clarify", "Начало срока приёмки · нужно уточнить", candidate,
                                    f"{name} · {ref.location}", ref.text,
                                    "Длительность указана, но не подтверждён отсчёт с получения результата.",
                                    "Уточните, с какой даты заказчик начинает проверку результата.")
    if code == "payment":
        for candidate in candidates:
            if not _after_act(candidate.normalized):
                return question("Не подтверждён отсчёт срока оплаты от подписания акта.",
                                "Уточните, с какого события начинается срок оплаты.", candidate)
    return None


@dataclass(frozen=True)
class Requirement:
    title: str
    missing: str
    severity: str
    recommendation: str


_CONDITIONS = {
    "act": Requirement(
        "Оформление приёмки актом", "Нет условия об акте приёмки", "medium",
        "Стороны оформляют приёмку актом оказанных услуг.",
    ),
    "confidentiality": Requirement(
        "Конфиденциальность", "Нет условия о конфиденциальности", "medium",
        "Стороны обязуются сохранять конфиденциальность переданных сведений.",
    ),
    "price_change": Requirement(
        "Одностороннее изменение цены", "Нет ограничения на изменение цены", "high",
        "Изменение цены допускается только по соглашению сторон.",
    ),
}


def _position(code: str, text: str, hinted: bool = False) -> str:
    """Распознанная позиция источника или договора по качественному условию."""
    if code == "act":
        if not _ACT.search(text) or _other_act(text):
            return "absent"
        # Учитываем отрицание всей конструкции и уточнения между актом и запретом.
        # Границы предложения защищают от переноса запрета из следующего условия.
        if re.search(
            r"\bбез\s+(?:\w+ ){0,5}акт(?:а|ов)\b[^.!?;]{0,100}?\b"
            r"(?:не (?:допуска|разреш)|нельзя|запрещ|недопустим|невозможн)|"
            r"\b(?:не (?:допуска|разреш)|запрещ|нельзя|недопустим)[^.!?;]{0,80}"
            r"\bбез\s+(?:\w+ ){0,5}акт(?:а|ов)\b", text,
        ):
            return "required"
        if re.search(
            r"без (?:\w+ ){0,4}акт\w*|не (?:оформля|подписыв|составля|предусмотр|требу)|по желанию|"
            r"не ?обязател|не явля\w* обязательн|не обязан\w* (?:подпис|оформ|состав)|"
            r"(?:подпис|оформ|состав)\w*[^.!?;]{0,65}\bакт\w*[^.!?;]{0,45}\bне обязан[ыа]?\b|"
            r"по усмотрению|безусловно принят\w* без|можно не (?:состав|подпис|оформ)|"
            r"оформление .{0,30}исключено|не нуж(?:ен|но)|можно обойтись без", text,
        ):
            return "waived"
        # Ссылка на акт в сроке платежа ещё не устанавливает порядок приёмки.
        if re.search(_PAYMENT_WORDS, text) and not re.search(r"стороны (?:подписывают|оформляют)", text):
            return "absent"
        if re.search(r"(?:односторонн\w*|единоличн\w*) акт|акт.{0,50}(?:односторонн|единоличн)", text):
            return "waived"
        # Для явно отложенного решения о подписях одного упоминания акта мало.
        if re.search(
            r"(?:подпис\w*|акт\w*)[^.;!?]{0,80}(?:позднее|позже|дополнительно|решат|еще не решен)|"
            r"(?:потребуется ли|нужна ли|не решен\w*|предстоит (?:согласовать|решить))"
            r"[^.;!?]{0,70}(?:подпис|оформлени\w* акта)", text,
        ):
            return "uncertain"
        if re.search(r"вправе|может|могут|при необходимости|если |по запросу", text):
            return "uncertain"
        if re.search(r"оформ|подпис|составл|подписями|подтвержд|фиксир|обязател|требу|составить|заверя|при наличии акта", text):
            return "required"
        if hinted and re.search(r"заверш|удостовер|приемк", text):
            return "required"
    elif code == "confidentiality":
        if not re.search(r"конфиденц|разглаш|раскрыв|раскрыт|тайн\w*|третьи[мх] лиц|посторонн|публиков|публикаци|огласк|секрет", text):
            return "absent"
        # Прямое разрешение раскрыть сведения одной стороне сохраняет силу,
        # даже если в предыдущем предложении другая обязана хранить тайну.
        if re.search(
            r"(?<!не )(?:вправе|может|разрешено)\s+(?:свободно )?(?:передавать|раскрывать|разглашать|публиковать)"
            r"[^.;!?]{0,90}\bбез (?:ограничений|согласи\w*|разрешения)", text,
        ):
            return "waived"
        if re.search(
            r"не (?:разглаш|раскры|о?публиков|сообщ|переда)|"
            r"не (?:вправе|могут|может|разрешается)[^.;!?]{0,65}(?:разгла|переда|раскры|сообщ|о?публиков|распростран)|"
            r"(?:разглаш|публикаци|раскрыт)\w* .{0,60}?(?:запрещ|не допуска|не разреш)|"
            r"(?:разглаш|публиков|публикаци|раскры|переда)\w*.{0,60}только (?:при |с ).{0,25}согласи", text,
        ):
            return "required"
        if re.search(
            r"не обяз\w* (?:соблюд|сохран|хран)|не требу|отсутству|не являют|не счита|"
            r"(?:вправе|обязан\w*|обязу\w*|допуска\w*|разреш\w*|мож[еун]\w*) "
            r"(?:свободно |без [^.;!?]{0,45} )?(?:разгла|переда|раскры|сообщ|о?публиков|распростран)|"
            r"(?:разглаш|раскрыт)\w* (?:допуска|разреш)|не распространя|"
            r"(?:раскры|публиков|публикаци|разглаш)\w*.{0,55}без (?:\w+ ){0,3}(?:соглас|разреш)", text,
        ):
            return "waived"
        if re.search(
            r"обяз|не разглаш|не раскры|не переда|запре|не допуска|не подлеж|не вправе|сохран|соблюд|"
            r"не могут|не разгла|не подлежа|неразглашен|не сообща|хран\w* в секрете|не публиков", text,
        ):
            return "required"
        if hinted and re.search(r"защищ|остаются между|охраня|держат в тайне", text):
            return "required"
    else:
        if not re.search(r"цен[аыуеой]|стоимост|тариф|вознагражден|расценк|сумм[ауые] (?:за |к оплате|договора)", text):
            return "absent"
        if not re.search(
            r"измен|меня|поменя|повыс|повыш|пересм|увелич|фиксирован|корректир|индексир|"
            r"пересчит|поднят|сни[зж]|уменьш|варьир", text,
        ):
            return "absent"
        if re.search(
            r"не (?:запре|исключ|требу\w*.{0,35}соглас)|согласи\w*.{0,35}не требу|"
            r"без необходимости .{0,25}соглас", text,
        ):
            return "waived"
        if re.search(
            r"не (?:вправе|может|могут|допуска|подлеж|меня|измен)|нельзя|запре|неизмен|фиксирован|исключен|"
            r"нет права|не име\w* права|исключ(?:ить|ают|ающ|ается)[^.;!?]{0,60}(?:пересм|измен|односторон)|"
            r"(?:необходимо|требуется) (?:(?:взаимное|обоюдное|письменное) ){0,2}согласи[ея] (?:обеих сторон|сторон|"
            r"заказчика и исполнителя|исполнителя и заказчика)|"
            r"(?:только|лишь|исключительно) (?:при |с |по |после |путем |на основании )(?:\w+\s+){0,4}(?:согла|одобр|подпис)|"
            r"(?:по |с )(?:\w+\s+){0,3}(?:соглашению|согласия|согласованию) (?:обеих )?сторон|"
            r"(?:требу\w*|должны|обязаны) (?:\w+\s+){0,4}соглашени|"
            r"по (?:письменному |взаимному )?дополнительному соглашению", text,
        ):
            return "required"
        if re.search(
            r"односторонн|без (?:\w+ ){0,3}согла|самостоятельно|по (?:своему|собственному) усмотрению|"
            r"единоличн|вправе сам[ао]? |(?:вправе|может).{0,65}(?:уведомлен|по письму)|"
            r"(?:установ|измен|пересм|повы[сш])\w*.{0,55}в односторонн", text,
        ):
            return "waived"
        if hinted and re.search(r"уведомив|поставив в известность|сообщив", text):
            return "waived"
    return "uncertain"


def _confidentiality_coverage(text: str) -> set[str]:
    """Определить явно названных обязанных лиц. Не домысливаем адресата."""
    parties = {"заказчик", "исполнитель"}
    only = re.search(r"(?:исключительно|только|лишь) (?:на |у )?(заказчик|исполнитель|исполнител)", text)
    if only:
        return {"заказчик" if only[1] == "заказчик" else "исполнитель"}
    excluded = re.search(r"(заказчик|исполнитель) (?:освобожд|свободен|не обязан)", text)
    if excluded:
        return parties - {excluded[1]}
    if re.search(
        r"(?:обе |все )?стороны (?:обяз|не |сохран|соблюд|держат|хран|гарант)|кажд\w* (?:из )?сторон|"
        r"обеих сторон|обоих участников|ни одна (?:из сторон|сторона)|заказчик и исполнитель|исполнитель и заказчик|"
        r"ни (?:заказчик,? ни исполнитель|исполнитель,? ни заказчик)", text,
    ):
        return parties
    return set(re.findall(r"\b(заказчик|исполнитель) (?:обяз|не |сохран|хран|соблюд|гарант)", text))


def _condition_finding(data, code, rows, references, hint):
    condition = _CONDITIONS[code]
    rules = [(name, row, _position(code, row.normalized)) for name, row in references]
    rules = [item for item in rules if item[2] != "absent"]
    positions = [(row, _position(code, row.normalized, row == hint)) for row in rows]
    positions = [(row, state) for row, state in positions if state != "absent"]
    first = positions[0][0] if positions else None
    if not rules:
        return _finding(data, code, "clarify", f"{condition.title} · нет основания", first,
                        "Шаблон и регламент", "",
                        "Не удалось установить требование по предоставленным материалам.",
                        "Проверьте, действует ли это требование для данной сделки.")
    name, rule, state = rules[0]
    source = f"{name} · {rule.location}"
    states = {position for _, _, position in rules}
    if "required" in states and "waived" in states:
        other_name, other, _ = next(item for item in rules if item[2] != state)
        return _finding(data, code, "clarify", f"{condition.title} · источники расходятся",
                        first, source, rule.text,
                        f"Есть другое условие ({other_name}, {other.location}) — «{other.text}».",
                        "Уточните приоритет документов и применимое условие у ответственного сотрудника.")
    if "uncertain" in states and len(states) == 1:
        return _finding(data, code, "clarify", f"{condition.title} · нужно уточнить", first,
                        source, rule.text, "Формулировка источника допускает разные трактовки.",
                        "Уточните, обязательно ли это условие для данной сделки.")
    if "required" not in states:
        return None
    name, rule, _ = next(item for item in rules if item[2] == "required")
    source = f"{name} · {rule.location}"
    suggestion = condition.recommendation
    if code == "act" and "двусторонн" in rule.normalized:
        suggestion = "Стороны оформляют приёмку двусторонним актом оказанных услуг."
    if code == "price_change" and "письменн" in rule.normalized:
        suggestion = "Изменение цены допускается только по письменному соглашению сторон."
    # Ссылка на недоступный документ сама по себе не подтверждает условие.
    indirect = next((r for r, state in positions if state != "waived" and re.search(
        r"(?:определен|указан|приведен|установлен|изложен|регулиру|предусмотрен|содержат)"
        r"\w*[^.;!?]{0,40}(?:приложени|отдельн\w* (?:соглашени|документ))|"
        r"(?:согласно|в соответствии с) (?:приложени|отдельн\w* (?:соглашени|документ))", r.normalized,
    )), None)
    if indirect and not any(state == "waived" for _, state in positions):
        return _finding(data, code, "clarify", f"{condition.title} · нужно уточнить", indirect,
                        source, rule.text, "Условие отсылает к другому документу. По одной ссылке его нельзя подтвердить.",
                        "Запросите указанный документ и сверьте его условия с требованием.")
    if not positions:
        if code == "act":
            unrelated = next((r for r in rows if _other_act(r.normalized)), None)
            if unrelated:
                return _finding(data, code, condition.severity, condition.missing, unrelated,
                                source, rule.text, "Упомянутый акт относится к другому событию. "
                                "Не найдено требование оформить акт приёмки услуг.", suggestion)
        return _finding(data, code, condition.severity, condition.missing, None, source, rule.text,
                        "В договоре не найдено условие, которое требует источник.",
                        suggestion)
    present = {state for _, state in positions}
    if "required" in present and "waived" in present:
        locations = ", ".join(row.location for row, _ in positions[:4])
        return _finding(data, code, "clarify", f"{condition.title} · противоречие", first,
                        source, rule.text, f"В договоре найдены разные условия ({locations}).",
                        "Уточните, какое условие должно действовать, и согласуйте редакцию.")
    if "waived" in present:
        row = next(row for row, state in positions if state == "waived")
        explanation = {
            "price_change": "Проект позволяет одной стороне менять цену без согласования с другой.",
            "confidentiality": "Договор допускает раскрытие сведений, подлежащих защите.",
            "act": "Проект допускает приёмку без обязательного акта.",
        }[code]
        return _finding(data, code, condition.severity, condition.title, row, source, rule.text,
                        explanation, suggestion)
    if code == "confidentiality" and "required" in present:
        required_by = next(((name, item) for name, item, state in rules
                            if state == "required" and len(_confidentiality_coverage(item.normalized)) == 2), None)
        covered = set().union(*(_confidentiality_coverage(item.normalized)
                                for item, state in positions if state == "required"))
        if required_by and len(covered) == 1:
            name, rule = required_by
            missing = "исполнителя" if "заказчик" in covered else "заказчика"
            return _finding(data, code, condition.severity, "Конфиденциальность · обязательства сторон",
                            first, f"{name} · {rule.location}", rule.text,
                            f"Требование относится к обеим сторонам. Обязанность {missing} сохранять "
                            "конфиденциальность не подтверждена.", suggestion)
    if "required" not in present:
        return _finding(data, code, "clarify", f"{condition.title} · нужно уточнить", first,
                        source, rule.text, "В пункте не удалось однозначно подтвердить требование.",
                        "Сверьте формулировку с источником и уточните обязательства сторон.")
    return None


def _verify_quotes(data: dict, finding: dict, retrieval: Retriever) -> dict:
    """Сверяем обе цитаты и координаты с активной редакцией каждого входа."""
    row_text, quote = finding["quote"], finding["source_quote"]
    valid_clause = not row_text or any(
        item.location == finding["location"] and item.text == row_text
        for item in retrieval.rows["contract"]
    )
    source, _, location = finding["source"].partition(" · ")
    if source == LABELS["deal"]:
        field = _NUMERIC[finding["code"]][0]
        valid_source = quote == str(data["deal"].get(field, ""))
    else:
        valid_source = not quote or any(
            key in {"template", "policy"} and LABELS[key] == source and
            any(item.location == location and item.text == quote for item in retrieval.rows[key])
            for key in LABELS
        )
    if valid_source and valid_clause:
        return finding
    # Если основание нельзя воспроизвести, не выдаём первоначальное предложение.
    return _finding(data, finding["code"], "clarify", "Требуется проверка основания", None,
                    "Материалы проверки", "", "Не удалось подтвердить точную цитату или её источник.",
                    "Сверьте условие с актуальными документами и параметрами сделки.")


def analyze(data: dict, hints: dict | None = None) -> list[dict]:
    """По одному замечанию на условие. Результат всегда требует решения сотрудника."""
    retrieval = Retriever(data)
    hints = hints if isinstance(hints, dict) else {}
    findings = []
    for code in (*_NUMERIC, *_CONDITIONS):
        check = _numeric_finding if code in _NUMERIC else _condition_finding
        rows = retrieval.prioritized(code, "contract")
        references = [(LABELS[key], row)
                      for key in ("template", "policy") for row in retrieval.prioritized(code, key)]
        finding = check(data, code, rows, references, _hint(rows, hints, code))
        if finding:
            findings.append(_verify_quotes(data, finding, retrieval))
    priority = {"high": 0, "medium": 1, "clarify": 2}
    return sorted(findings, key=lambda finding: priority[finding["severity"]])
