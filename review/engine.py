"""Сверка шести условий договора с параметрами сделки и внутренними документами."""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from . import classification
from .amounts import CONFLICTING_AMOUNT, extract_amount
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
    # Модель возвращает номер целой строки. Выдержка без частицы «не»
    # или без оговорки о втором варианте не должна считаться указателем.
    matches = [row for row in rows if quote.strip() == row.text]
    return matches[0] if len(matches) == 1 else None


def _finding(data, code, kind, title, row, source, source_quote, reason, suggestion, *, confirm=False):
    return {
        "code": code, **classification.fields(code, kind, confirm=confirm), "title": title,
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
    "шестьдесят": 60, "шестидесяти": 60, "семьдесят": 70, "семидесяти": 70,
    "восемьдесят": 80, "восьмидесяти": 80, "девяносто": 90, "девяноста": 90,
}
_WORD = "(?:" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + ")"
_DAY = re.compile(
    rf"(?<![\w.,])(?P<number>\d{{1,5}}|{_WORD}(?:\s+{_WORD})?)"
    rf"(?:\s*\((?P<words>{_WORD}(?:\s+{_WORD})?)\))?"
    r"\s*(?P<unit>календарн\w*|рабоч\w*|банковск\w*)?\s*(?:день|дня|дней|дн\.?|суток|сутки)\b"
)
_AMOUNT_WORDS = (
    r"\b(?:стоимост|цен[аыуеой]|вознагражден|сумм[ауы]\s+(?:договора|сделки)|плата за услуги|"
    r"(?:итоговый|окончательный) бюджет (?:услуг|работ) (?:равен|составляет)\b|"
    r"гонорар|итого (?:к оплате|за весь)|сумм[ауы] к (?:о|у)плате|"
    r"сумм[ауы] (?:за|по) (?:\w+ ){0,2}(?:услуг|работ)|"
    r"за [^.;!?]{0,60}\bвсе (?:\w+ ){0,2}услуг\w*[^.;!?]{0,35}(?:уплач|платит|оплач|выплач|перечисл|вносит)|"
    r"за (?:весь (?:объем|комплекс|пакет|перечень|спектр) |все )?(?:услуг|работ)\w*.{0,85}(?:уплач|платит|оплач|выплач|перечисл|вносит))"
)
_PAYMENT_WORDS = (
    r"\b(?:оплат|оплач|предоплат|платеж|перечисл|выплат)|рассчитыва\w* с исполнител|плату за услуг|погаш\w*.{0,30}(?:долг|задолжен)|"
    r"(?:окончательн\w+ |срок |взаимо)расчет[аыу]?\b|"
    r"\bрасчет[аыу]?\s+(?:производ|осуществ|за услуг|за работ|с исполнител|по договор)|денежн\w* перевод|"
    r"(?:деньги|средств|вознагражден).{0,50}(?:зачисл|поступ|перевод)|"
    r"(?:поступ|зачисл).{0,45}(?:счет|средств|вознагражден)|"
    r"(?:переводит|перевести|уплатит|уплачивает)[^.;!?]{0,35}\b(?:сумм|ден(?:ьг|ежн)|вознагражден|средств|стоимост)"
)
_ACT = re.compile(r"\bакт(?:а|ом|у|е|ы|ов)?\b")
_OTHER_PAYMENT = re.compile(
    r"\b(?:возврат\w* (?:денежн\w* |излишне (?:пере\w+ |уплаченн\w* ))?(?:средств|денег|аванса|сумм)|"
    r"уплат\w* (?:штраф|неустойк|пен[ия])|оплат\w* (?:штраф|неустойк|пен[ия])|"
    r"возвраща\w* (?:денежн\w* )?(?:средств|залог|депозит|аванс))"
)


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
        r"акт\w* (?:осмотра|обследования|допуска\b|о выявлен|разногласий|проверки техники)|"
        r"\bакт(?:ом|у|а)? (?:возврата|передачи|выдачи) (?!услуг|работ|результат)|"
        r"возврат\w* (?:материал|документ|техник)|авари[ияю]", text,
    ))

_ACCEPT_WORDS = (
    r"приемк|принять|принимает|мотивированн\w+ отказ|подпис\w*\s+акт|"
    r"(?:провер[яки]|утвержд|одобр)\w*.{0,55}(?:результат|работ|отчет|документ|услуг)|"
    r"(?:заказчик|результат|отчет).{0,40}(?:проверя|проверк)|"
    r"\bзаказчик\b[^.;!?]{0,105}\b(?:проверяет|рассматривает)\b[^.;!?]{0,90}\b(?:получени|представлен|результат|отчет)|"
    r"\bзаказчик\b[^.;!?]{0,60}\bполучени\w*[^.;!?]{0,45}\b(?:проверяет|рассматривает)\b|"
    r"\b(?:заказчику на рассмотрение (?:результата|отчета)|"
    r"на рассмотрение (?:результата|отчета)[^.;!?]{0,60}\bзаказчику)\b|"
    r"\bпроверить\b[^.;!?]{0,50}\bзаказчик\b|\bпроверку\b[^.;!?]{0,45}\bотводит|"
    r"\bсрок (?:этой |такой )?проверки\b[^.;!?]{0,65}(?:получен|заказчик)|"
    r"\b(?:на |срок )проверк[уи]\b[^.;!?]{0,50}\bзаказчик(?:ом|у)?\b"
)
_NUMERIC = {
    "payment": ("payment_days", "Срок оплаты"),
    "amount": ("amount", "Стоимость услуг"),
    "acceptance": ("acceptance_days", "Срок приёмки"),
}
_CONFLICTING_DAYS = "Срок цифрами и прописью различается."


def _as_days(value: str) -> int:
    if value.isdigit():
        return int(value)
    words = [_NUMBERS[word] for word in value.split()]
    return sum(words) if len(words) == 1 or (words[0] >= 20 and words[1] < 10) else -1


def _outside_deal(code: str, text: str) -> bool:
    """Цена имущества, доплата за исправления и сроки исполнителя не заменяют условия сделки."""
    if code == "amount":
        return bool(re.search(
            r"\b(?:цена|стоимость) (?:\w+ ){0,5}(?:оборудования|имущества|материалов|инструмент\w*|"
            r"комплекта|прибор\w*|техники|аппаратуры|товара|запасных частей)\b|"
            r"\b(?:оценочная|залоговая|балансовая) стоимость (?:переданн|выданн|возвращаем)\w+\b", text,
        ) and not re.search(r"\b(?:услуг\w*|договор[ау]|оказани\w*|выполнени\w*|комплекта работ)\b", text))
    if code == "acceptance":
        return bool(re.search(
            r"исполнител[ью]\s+(?:самостоятельно |обязан |должен )?(?:провер|испытыва|тестиру)|"
            r"до (?:начала работ|передачи результата)|после (?:окончания )?приемки|"
            r"сохранност\w* оригинал\w*|устраня\w* (?:выявленн\w* )?(?:ошиб|дефект|недостат|опечат)", text,
        ) and not re.search(r"заказчик\w* (?:провер|принима|рассматрива)|срок приемки", text))
    return bool(re.search(r"\bбез (?:до|дополнительной о)плат", text)
                and not re.search(r"\b(?:оплачива|платеж|перечисля|срок оплаты)", text))


def _is_numeric_clause(code: str, text: str) -> bool:
    if _outside_deal(code, text):
        return False
    if code == "amount":
        # Статья расходов, которая уже включена в итог, не задаёт цену договора.
        if (re.search(r"(?:руб\w*|₽)[^.!?;]{0,40}(?:входит|включен\w*) в (?:\w+ ){0,2}(?:стоимост|цен)", text)
                and not re.search(r"(?:общая|итоговая|полная) (?:цена|стоимость)", text)):
            return False
        return bool(re.search(_AMOUNT_WORDS, text) and re.search(
            r"\b(?:руб(?:ль|ля|лей)?|rur|rub|тыс|млн|евро|доллар\w*|eur|usd)\b|[₽€$]|у\.е\.", text
        ))
    if code == "acceptance" and re.search(
        r"срок (?:приемки|проверки результата).{0,90}(?:отдельн\w* соглашен|позже|дополнительно|"
        r"не определен|приложени|согласуют после|будет согласован)", text
    ):
        return True
    if not re.search(r"\b(?:дн\w*|день|сут\w*|недел\w*|месяц\w*)\b", text):
        return False
    if _OTHER_PAYMENT.search(text):
        return False
    if code == "acceptance" and re.search(
        r"\b(?:хранит|хранени\w*|гаранти\w*|действия договора)\b", text,
    ) and re.search(r"(?:после|с (?:даты|момента)|со дня) (?:окончания )?приемки", text):
        return False
    if code == "acceptance" and (_other_act(text) or _after_act(text) or re.search(
        r"приемк\w* (?:оборудования|товара|помещения|материалов|имущества)|"
        r"не относится к (?:оказанию )?услугам|провер\w* (?:техники|оборудования|счета|реквизитов)", text,
    )):
        return False
    if code == "payment":
        return bool(re.search(_PAYMENT_WORDS, text))
    return bool(re.search(_ACCEPT_WORDS, text) and not re.search(_PAYMENT_WORDS, text))


_NON_CALENDAR = "Для сравнения нужны календарные дни. Единица в договоре отличается или пропущена."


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
    words = _as_days(day["words"]) if day["words"] else value
    if value < 0 or words < 0:
        return None, "Срок записан неоднозначно."
    if value != words:
        return None, _CONFLICTING_DAYS
    if re.search(r"\b(?:не менее|не ранее|минимум|приблизительно|ориентировочно|около)\b", text):
        return None, "В пункте указан приблизительный срок или только нижняя граница."
    if re.search(r"\b(?:не составляет|не рав\w*|не в течение|не через|не за|не)\s*$", text[:day.start()]):
        return None, "В договоре отрицается указанный срок. Действующий срок не подтверждён."
    if not day["unit"] or not day["unit"].startswith("календарн"):
        return None, _NON_CALENDAR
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


def _deal_label(code: str) -> str:
    source = f"Параметры сделки · {_NUMERIC[code][1].lower()}"
    if code == "payment":
        return source + " после подписания акта, в календарных днях"
    return source + (", ₽" if code == "amount" else ", в календарных днях")


_STATEMENTS = re.compile(r"(?<=[!?;])\s+|(?<=[а-я]\.)\s+(?=[а-я])|,\s+(?:но|однако|а)\s+")


def _numeric_parts(code: str, text: str) -> list[str]:
    """Разделяем указанные в одном пункте сроки, оставляя исходную цитату целиком."""
    if code == "amount":
        return [text] if _is_numeric_clause(code, text) else []
    parts = _STATEMENTS.split(text)
    if len(parts) == 1:
        return [text] if _is_numeric_clause(code, text) else []
    matched = [part for part in parts if _is_numeric_clause(code, part)]
    # Не теряем исключение без собственного подлежащего, например «иначе — 45 дней».
    if matched and any(
        _DAY.search(part) and not any(_is_numeric_clause(key, part) for key in ("acceptance", "payment"))
        and re.search(r"\b(?:иначе|или|либо|однако|если|в остальн|исключени|при |в случае)", part)
        for part in parts
    ):
        return [text]
    return matched


def _unresolved_term(code, rows):
    """Отсылка к приложению или несопоставимый срок не равны пропуску пункта."""
    topic = {
        "amount": r"(?:(?:цена|стоимость) (?:услуг|работ|договора)|сумма договора|общая стоимость|размер вознаграждения)",
        "payment": r"(?:срок\w* (?:оплаты|расчетов|платежа)|порядок оплаты|\bоплата\b|оплачива\w*)",
        "acceptance": r"(?:срок\w* (?:приемки|проверки результата)|порядок приемки)",
    }[code]
    reference = (r"приложени|отдельн\w* соглашени|спецификаци|уточн\w* позже|согласу(?:ют|ем)\b|"
                 r"будет (?:определ|согласован)|(?<!не )позднее")
    for row in rows:
        for part in _STATEMENTS.split(row.normalized):
            if not re.search(topic, part) or _outside_deal(code, part):
                continue
            if code == "payment" and _OTHER_PAYMENT.search(part):
                continue
            if code != "amount" and re.search(r"\b(?:не позднее|до|по)\s+\d{1,2}(?:[./]\d{1,2}|\s+[а-я]+)", part):
                return row, "В пункте указана дата. Без даты начала срока её нельзя сопоставить с числом дней."
            if re.search(reference, part):
                return row, "Пункт отсылает к другому документу или дальнейшему согласованию."
    return None, ""


def numeric_hint_allowed(code: str, text: str) -> bool:
    if _outside_deal(code, text):
        return False
    # Для перефразированного условия модель выбирает пункт. Чужой срок
    # (например, срок действия договора) по одному указателю не принимаем.
    pattern = {
        "payment": r"денежн|оплат|средств|кредитов|перевод|вознагражден|поступ",
        "amount": r"обойд|затрат|итого|выплат|бюджет|итог|уплат|сумм|выплач|стоимост|весь объем",
        "acceptance": r"результат|замечан|отчет|возражен|утвержд|подпис|рассмотр|проверк|проверить",
    }[code]
    unrelated = code == "acceptance" and (
        re.search(_PAYMENT_WORDS, text) or _other_act(text)
    )
    if code == "amount" and re.search(
        r"\b(?:аренд\w*|неустойк\w*|штраф\w*|убыт\w*|депозит\w*|пен[ия]\w*|смет[аыеу]|входит в|включен\w* в)\b", text,
    ):
        unrelated = True
    if code == "acceptance" and (_after_act(text) or _OTHER_PAYMENT.search(text)
                                 or re.search(r"срок хранения|хранит|гарантийн|оборудован|имуществ|приемк\w* товара", text)):
        unrelated = True
    if code == "payment" and re.search(
        r"возврат|возвраща|штраф|неустойк|залог|депозит|срок действия|пен[ия]\b", text,
    ):
        unrelated = True
    return not unrelated and bool(re.search(pattern, text))


def _numeric_finding(data, code, rows, references, hint, *, candidates=None):
    field, title = _NUMERIC[code]
    target = data["deal"].get(field)
    source = _deal_label(code)
    if candidates is None:
        candidates = [(row, part) for row in rows for part in _numeric_parts(code, row.normalized)]
    if not candidates and hint and numeric_hint_allowed(code, hint.normalized):
        candidates.append((hint, hint.normalized))
    row = candidates[0][0] if candidates else None

    def question(reason, suggestion, evidence=row, *, kind="clarify"):
        suffix = {"missing": "условие не найдено", "conflict": "противоречие", "clarify": "нужно уточнить"}
        return _finding(data, code, kind, f"{title} · {suffix[kind]}", evidence, source,
                        "" if target is None else str(target), reason, suggestion, confirm=True)

    if type(target) is not int or target < 0:
        return question("Отсутствует однозначное значение в параметрах сделки.",
                        "Сверьте карточку сделки и внесите согласованное значение.")
    expected = _display(Decimal(target), code)
    for name, reference in references:
        for part in _numeric_parts(code, reference.normalized):
            limit, _ = _extract_number(code, part)
            if limit is not None and limit != target:
                return _finding(data, code, "conflict", f"{title} · источники расходятся", row,
                                f"{name} · {reference.location}", reference.text,
                                f"В параметрах сделки указано {expected}. Условие источника отличается.",
                                "Уточните применимую редакцию и допустимость отклонения.")
    if not row:
        indirect, reason = _unresolved_term(code, rows)
        if indirect:
            return question(reason, f"Запросите подтверждение значения по карточке сделки ({expected}).", indirect)
        return question("В тексте не удалось найти однозначное условие для сравнения.",
                        f"Уточните, где в договоре зафиксировано значение {expected}.", kind="missing")
    measurements = []
    for candidate, part in candidates:
        value, error = _extract_number(code, part)
        if error:
            if len(candidates) == 1 and error == _NON_CALENDAR:
                period = _DAY.search(part)
                if period and period["unit"] and period["unit"].startswith(("рабоч", "банковск")):
                    reason = (f"Договор устанавливает {period[0]}, а в карточке — {expected}. "
                              "Сроки в разных единицах нельзя приравнивать.")
                    correction = f"Укажите {title.lower()} в календарных днях по карточке сделки ({expected})."
                    if code == "payment" and _as_days(period["number"]) == target:
                        return question(reason, correction, candidate)
                    return _finding(data, code, "deviation", f"{title} указан в других единицах", candidate,
                                    source, str(target), reason, correction)
            kind = "conflict" if error in (CONFLICTING_AMOUNT, _CONFLICTING_DAYS) else "clarify"
            return question(error, f"Проверьте формулировку по карточке сделки ({expected}).", candidate, kind=kind)
        measurements.append(value)
    if len(set(measurements)) > 1:
        distinct = {}
        for (candidate, _), value in zip(candidates, measurements, strict=True):
            distinct.setdefault(value, f"{candidate.location} — {_display(value, code)}")
        positions = ", ".join(list(distinct.values())[:4])
        deviation = next(candidate for (candidate, _), value in zip(candidates, measurements, strict=True)
                         if value != target)
        return question(f"Условия в договоре расходятся ({positions}).",
                        f"Согласуйте одно значение с учётом карточки сделки ({expected}).", deviation, kind="conflict")
    actual = measurements[0]
    if actual != target:
        correction = {
            "payment": f"Срок оплаты услуг составляет {expected} со дня подписания акта.",
            "acceptance": f"Срок приёмки результата составляет {expected}.",
            "amount": f"Общая стоимость услуг составляет {expected}.",
        }[code]
        reason = f"В проекте — {_display(actual, code)}, по сделке — {expected}."
        if code == "payment" and any(not _after_act(part) for _, part in candidates):
            reason += " Также проверьте начало срока. По сделке срок отсчитывается от подписания акта."
        return _finding(data, code, "deviation", f"{title} отличается", row, source, str(target), reason, correction)
    if code == "acceptance":
        for candidate, part in candidates:
            if not re.search(r"(?:с (?:момента|даты)|со дня|после) (?:отправки|направления|отсылки)", part):
                continue
            for name, ref in references:
                if re.search(r"(?:приемк|проверк).{0,95}(?:с (?:даты |момента |его )?|со дня |после )получения", ref.normalized):
                    return _finding(data, code, "deviation", "Начало срока приёмки отличается", candidate,
                                    f"{name} · {ref.location}", ref.text,
                                    "Отсчёт начинается с отправки, хотя источник требует считать срок с получения результата.",
                                    "Укажите получение результата заказчиком как начало срока проверки.")
        # Если источник прямо устанавливает точку отсчёта, проверяем и её,
        # сохраняя адрес требования для сотрудника.
        origin = next(((name, ref) for name, ref in references
                       if re.search(r"(?:проверк|приемк)[^.;!?]{0,55}отсчитыва\w* от получения", ref.normalized)), None)
        if origin:
            name, ref = origin
            for candidate, part in candidates:
                if not re.search(r"получ|переда|предоставления|поступлен", part):
                    return _finding(data, code, "clarify", "Начало срока приёмки · нужно уточнить", candidate,
                                    f"{name} · {ref.location}", ref.text,
                                    "Длительность указана, но не подтверждён отсчёт с получения результата.",
                                    "Уточните, с какой даты заказчик начинает проверку результата.")
    if code == "payment":
        for candidate, part in candidates:
            if (not _after_act(part) and re.search(
                    r"(?:после|со? (?:дня|даты|момента)) (?:выставления|выписки) (?:\w+ ){0,2}счета\b", part)):
                return _finding(data, code, "deviation", "Начало срока оплаты отличается", candidate,
                                source, str(target),
                                "Срок привязан к выставлению счёта. В карточке отсчёт начинается с подписания акта.",
                                f"Срок оплаты услуг составляет {expected} со дня подписания акта.")
            if re.search(r"независимо от (?:даты )?подписания (?:\w+ ){0,2}акта", part):
                return _finding(data, code, "deviation", "Начало срока оплаты отличается", candidate,
                                source, str(target), "Договор прямо исключает привязку оплаты к подписанию акта.",
                                f"Срок оплаты услуг составляет {expected} со дня подписания акта.")
            if not _after_act(part):
                if re.search(
                    r"(?:после|со? (?:дня|даты|момента)) (?:получения|передачи) "
                    r"(?:заказчиком |исполнителем )?(?:материалов|результата)\b", part,
                ) and not _ACT.search(part):
                    return _finding(data, code, "deviation", "Начало срока оплаты отличается", candidate,
                                    source, str(target),
                                    "Отсчёт привязан к передаче или получению результата. "
                                    "По сделке срок начинается с подписания акта.",
                                    f"Срок оплаты услуг составляет {expected} со дня подписания акта.")
                return question("Не подтверждён отсчёт срока оплаты от подписания акта.",
                                "Уточните, с какого события начинается срок оплаты.", candidate)
    return None


@dataclass(frozen=True)
class Requirement:
    title: str
    missing: str
    recommendation: str


_CONDITIONS = {
    "act": Requirement(
        "Оформление приёмки актом", "Нет условия об акте приёмки",
        "Стороны оформляют приёмку актом оказанных услуг.",
    ),
    "confidentiality": Requirement(
        "Конфиденциальность", "Нет условия о конфиденциальности",
        "Стороны обязуются сохранять конфиденциальность переданных сведений.",
    ),
    "price_change": Requirement(
        "Одностороннее изменение цены", "Нет ограничения на изменение цены",
        "Изменение цены допускается только по соглашению сторон.",
    ),
}


def _published_rate(statement: str) -> bool:
    """Новый тариф одной стороны начинает действовать при публикации."""
    return bool(re.search(
        r"\b(?:тариф\w*|расценк\w*|прейскурант\w*) (?:исполнителя|заказчика)\b"
        r"(?:,? котор\w+)? (?:применя\w*|действу\w*|вступа\w* в силу) "
        r"(?:автоматически|(?:с (?:даты|момента)|со дня|после) (?:их |его )?(?:публикации|опубликования))",
        statement,
    ) and not re.search(r"согласован|согласия|соглашени|утвержден|одобрен|не допуска|запрещ", statement))


def _sharing_exception(text: str) -> bool:
    """Проверяем исключение из запрета именно на передачу сведений."""
    for match in re.finditer(
        r"\b(?:ограничени\w*|запрет\w*|требовани\w*|правил\w*) "
        r"не (?:распространя\w* на|каса\w*) |(?:исключение составля\w*|за исключением) ", text,
    ):
        exception = re.split(r"[.;!?]", text[match.end():], maxsplit=1)[0]
        if (re.search(r"\b(?:передач|разглаш|раскрыти)\w* (?:\w+ ){0,3}(?:сведени|данн|информаци|материал)", exception)
                and re.search(r"партнер|подрядчик|аффилирован|консультант|третьи[мх] лиц", exception)
                and not re.search(r"(?:с |после |при |по )(?:\w+ ){0,3}(?:согласи|согласован|разрешени)", exception)):
            return True
    return False


def _position(code: str, text: str, hinted: bool = False) -> str:
    if code == "act":
        # Отдельные требования к акту могут противоречить друг другу.
        # Соседний срок оплаты сам по себе не устанавливает правила приёмки.
        parts = _STATEMENTS.split(text)
        if len(parts) > 1 and (re.search(_PAYMENT_WORDS, text) or sum(bool(_ACT.search(p)) for p in parts) > 1):
            statements = []
            for part in parts:
                # Уточнение о подписях может не повторять слово «акт».
                if (statements and _ACT.search(statements[-1]) and not _ACT.search(part)
                        and "подпис" in part and not re.search(_PAYMENT_WORDS, part)):
                    statements[-1] += " " + part
                else:
                    statements.append(part)
            positions = {_stance(code, part, hinted) for part in statements}
            if {"required", "waived"} <= positions:
                return "conflict"
            for position in ("waived", "required", "uncertain"):
                if position in positions:
                    return position
    # У запрета и разрешения могут быть разные предметы в пределах одного
    # пункта. Не переносим модальность соседнего предложения на изменение цены.
    if code == "price_change":
        statements = _STATEMENTS.split(text)
        positions = set()
        for part in statements:
            if _published_rate(part):
                if re.search(r"\b(?:исключени|кроме)", part):
                    return "waived"
                positions.add("waived")
            else:
                positions.add(_stance(code, part, hinted))
        if "required" in positions and any(
            re.search(r"(?:вправе|может)[^.;!?]{0,40}(?:измен|повы[сш]|увелич|пересм)\w* ее\b", part)
            and re.search(r"односторонн|самостоятельно|без (?:\w+ ){0,2}согла", part)
            for part in statements
        ):
            return "conflict"
        positions.discard("absent")
        if {"required", "waived"} <= positions:
            return "conflict"
        if "waived" in positions:
            return "waived"
        if "required" in positions:
            return "required"
        if "uncertain" in positions:
            return "uncertain"
    return _stance(code, text, hinted)


def _stance(code: str, text: str, hinted: bool = False) -> str:
    """Распознанная позиция источника или договора по качественному условию."""
    if code == "act":
        if not _ACT.search(text) or _other_act(text):
            return "absent"
        # Начало отсчёта срока само по себе не обязывает оформлять акт.
        if _after_act(text) and len(_ACT.findall(text)) == 1 and not re.search(
            r"приемк\w*[^.;!?]{0,40}(?:завершен|состоявш|заверша|считается)", text
        ):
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
            r"\bакт(?: приемки)?(?: (?:оказанных |выполненных )?(?:услуг|работ))? не (?:применя|использу)|"
            r"без (?:\w+ ){0,4}акт\w*|не (?:оформля|подписыв|составля|предусмотр|требу)|по желанию|"
            r"не (?:вправе|может|могут) (?:подпис|оформ|состав)\w* акт\b|"
            r"не ?обязател|не явля\w* обязательн|не обязан\w* (?:подпис|оформ|состав)|"
            r"(?:подпис|оформ|состав)\w*[^.!?;]{0,65}\bакт\w*[^.!?;]{0,45}\bне обязан[ыа]?\b|"
            r"по усмотрению|безусловно принят\w* без|можно не (?:состав|подпис|оформ)|"
            r"оформление .{0,30}исключено|не нуж(?:ен|но)|можно обойтись без", text,
        ):
            return "waived"
        # Ссылка на акт в сроке платежа ещё не устанавливает порядок приёмки.
        if re.search(_PAYMENT_WORDS, text) and not re.search(r"стороны (?:подписывают|оформляют)", text):
            return "absent"
        # Подписание в одиночку отличается от очередности подписей.
        if re.search(
            r"(?<!не )(?:подписывает|подпишет|подписан)\s+(?:только|лишь|исключительно)\s+"
            r"(?:исполнител[ья]|заказчик[а]?|одн[аой]+ (?:из )?сторон\w*)\b|"
            r"(?<!не )(?:только|лишь|исключительно) (?:исполнитель|заказчик) подписывает акт\b", text,
        ) and not re.search(r"перв(?:ым|ой)|затем|следом|по очереди|на первом этапе", text):
            return "waived"
        if re.search(r"(?<!не )достаточно (?:одной )?подписи (?:исполнителя|заказчика|одной стороны)", text):
            return "waived"
        for statement in _STATEMENTS.split(text):
            if not re.search(
                r"(?:односторонн\w*|единоличн\w*) акт|акт\w*[^.;!?]{0,50}(?:односторонн|единоличн)|"
                r"(?:единолично|в одностороннем порядке) (?:подпис|оформ|состав)\w* (?:\w+ ){0,3}акт\b",
                statement,
            ):
                continue
            if re.search(r"не (?:вправе|может|допуска|разреш|позвол|единолично)|нельзя|запрещ|недопустим", statement):
                continue
            return "waived"
        # Для явно отложенного решения о подписях одного упоминания акта мало.
        if re.search(
            r"(?:подпис\w*|акт\w*)[^.;!?]{0,80}(?:позднее|позже|дополнительно|решат|еще не решен|в дальнейшем)|"
            r"кто (?:именно )?(?:должен |будет )?(?:его )?подпис|"
            r"(?:потребуется ли|нужна ли|не решен\w*|предстоит (?:согласовать|решить))"
            r"[^.;!?]{0,70}(?:подпис|оформлени\w* акта)", text,
        ):
            return "uncertain"
        if re.search(r"(?<!не )\b(?:вправе|может|могут)|при необходимости|если |по запросу", text):
            return "uncertain"
        if re.search(r"оформ|подпис|составл|подписями|подтвержд|фиксир|обязател|требу|составить|заверя|при наличии акта|двусторонн\w* акт", text):
            return "required"
        if hinted and re.search(r"(?:завершени\w*|приемк\w*) (?:\w+ ){0,3}удостоверя\w* актом", text):
            return "required"
    elif code == "confidentiality":
        if not re.search(r"конфиденц|разглаш|раскрыв|раскрыт|тайн\w*|третьи[мх] лиц|посторонн|публиков|публикаци|огласк|секрет", text):
            return "absent"
        if _sharing_exception(text):
            return "waived"
        # Разрешение только после согласия совместимо с общим запретом.
        if (re.search(r"\b(?:разглаш\w*|раскры\w*|переда\w*)[^.;!?]{0,80}\b(?:с|по|при) "
                      r"(?:наличии |получении )?(?:предварительн\w* |письменн\w* ){0,2}согласи[яию]\b", text)
                and not re.search(r"\bбез\b|не требу|независимо от|не нужд", text)):
            return "required"
        # Прямое разрешение раскрыть сведения одной стороне сохраняет силу,
        # даже если в предыдущем предложении другая обязана хранить тайну.
        if re.search(r"не нес\w* (?:никаких )?обязанност\w* (?:по|в части)|"
                     r"(?:освобожд\w*|свобод\w*) от (?:обязанност\w* )?(?:хран|соблюд|сохран|неразглаш)", text):
            return "waived"
        if re.search(
            r"(?<!не )(?:вправе|может|разрешено)\s+(?:свободно )?(?:передавать|раскрывать|разглашать|публиковать)"
            r"[^.;!?]{0,90}\bбез (?:ограничений|согласи\w*|разрешения)", text,
        ):
            return "waived"
        if re.search(
            r"(?:раскрытие|передача|разглашение)[^.;!?]{0,65}требу\w* (?:письменного )?согласи|"
            r"(?:запрещено|запрещается|нельзя) (?:\w+ ){0,2}(?:разглаш|раскры|публиков|переда)|"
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
            r"не могут|не разгла|не подлежа|неразглашен|не сообща|хран\w* в (?:секрете|тайне)|не публиков", text,
        ):
            return "required"
        if re.search(r"\b(?:стороны|участники|исполнитель|заказчик) (?:держат|держит) в тайне\b", text):
            return "required"
        if hinted and re.search(r"(?:стороны|участники)[^.;!?]{0,40}(?:защищают|охраняют)", text):
            return "required"
    else:
        if not re.search(r"\b(?:цен[аыуеой]|стоимост|тариф|вознагражден|расценк|сумм[ауые] (?:за |к оплате|договора)|пересмотр суммы\b)", text):
            return "absent"
        if not re.search(
            r"измен|меня|поменя|повыс|повыш|пересм|увелич|\bфиксирован|корректир|индексир|"
            r"пересчит|поднят|сни[зж]|уменьш|варьир", text,
        ):
            return "absent"
        if re.search(
            r"не (?:запре|исключ|требу\w*.{0,35}соглас)|(?:согласи|согласовани|одобрени)\w*.{0,35}не требу|"
            r"без необходимости .{0,25}соглас|не (?:нужно|требуется) (?:\w+ ){0,3}одобрени|"
            r"запрет[^.!?;]{0,70}(?:снят|отменен|не действует|отсутствует)", text,
        ):
            return "waived"
        if re.search(
            r"\bбез права (?:на )?(?:\w+ ){0,4}(?:меня|измен|повы[сш]|увелич|пересм|индексир|корректир)|"
            r"не (?:вправе|может|могут|допуска|разреш|позвол|подлеж|меня|измен)|нельзя|запре|неизмен|\bфиксирован|исключен|"
            r"недопустим|не предусмотрен\w*[^.;!?]{0,25}(?:пересм|измен)|"
            r"нет права|не име\w* права|исключ(?:ить|ают|ающ|ается)[^.;!?]{0,60}(?:пересм|измен|односторон)|"
            r"(?:необходимо|требуется|требует) (?:(?:взаимн|обоюдн|письменн)(?:ое|ого) ){0,2}(?:согласи|соглашени|одобрени)[ея] (?:обеих сторон|сторон|"
            r"заказчика и исполнителя|исполнителя и заказчика)|"
            r"(?:только|лишь|исключительно) (?:при |с |по |после |путем |на основании )(?:\w+\s+){0,4}(?:согла|одобр|подпис)|"
            r"(?:по |с )(?:\w+\s+){0,3}(?:соглашению|согласия|согласованию) (?:обеих )?сторон|"
            r"(?:требу\w*|должны|обязаны) (?:\w+\s+){0,6}соглашени|"
            r"по (?:письменному |взаимному )?дополнительному соглашению", text,
        ):
            return "required"
        if re.search(
            r"односторонн|без (?:\w+ ){0,3}согла|самостоятельно|по (?:своему|собственному) усмотрению|"
            r"единоличн|вправе сам[ао]? |(?:вправе|может).{0,65}(?:уведомлен|по письму|поставив в известность)|"
            r"(?:установ|измен|пересм|повы[сш])\w*.{0,55}в односторонн", text,
        ):
            return "waived"
        if hinted and re.search(r"(?:вправе|может|разрешается)[^.;!?]{0,70}(?:уведомив|сообщив)", text):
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
    return set(re.findall(r"\b(заказчик|исполнитель) (?:обяз|не |сохран|хран|соблюд|гарант|держит)", text))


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
    states = {position for _, _, position in rules}
    if "conflict" in states:
        name, rule, _ = next(item for item in rules if item[2] == "conflict")
        return _finding(data, code, "conflict", f"{condition.title} · противоречие в источнике",
                        first, f"{name} · {rule.location}", rule.text,
                        "В одном пункте источника найдены и разрешение, и ограничение.",
                        "Уточните применимое требование у ответственного сотрудника.")
    if "required" in states and "waived" in states:
        name, rule, _ = next(item for item in rules if item[2] == "required")
        other_name, other, _ = next(item for item in rules if item[2] == "waived")
        return _finding(data, code, "conflict", f"{condition.title} · источники расходятся",
                        first, f"{name} · {rule.location}", rule.text,
                        f"Есть другое условие ({other_name}, {other.location}) — «{other.text}».",
                        "Уточните приоритет документов и применимое условие у ответственного сотрудника.")
    if states == {"uncertain"}:
        name, rule, _ = rules[0]
        return _finding(data, code, "clarify", f"{condition.title} · нужно уточнить", first,
                        f"{name} · {rule.location}", rule.text, "Формулировка источника допускает разные трактовки.",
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
                return _finding(data, code, "missing", condition.missing, unrelated,
                                source, rule.text, "Упомянутый акт относится к другому событию. "
                                "Не найдено требование оформить акт приёмки услуг.", suggestion)
        return _finding(data, code, "missing", condition.missing, None, source, rule.text,
                        "В договоре не найдено условие, которое требует источник.",
                        suggestion)
    present = {state for _, state in positions}
    if "conflict" in present:
        row = next(row for row, state in positions if state == "conflict")
        return _finding(data, code, "conflict", f"{condition.title} · противоречие", row,
                        source, rule.text, "В одном пункте договора выявлены и разрешение, и ограничение.",
                        "Проверьте исключения из правила и согласуйте непротиворечивую редакцию.")
    if "required" in present and "waived" in present:
        positive = next(row for row, state in positions if state == "required")
        exception = next(row for row, state in positions if state == "waived")
        return _finding(data, code, "conflict", f"{condition.title} · противоречие", exception,
                        source, rule.text, f"Условия в договоре расходятся ({exception.location}, {positive.location}). "
                        f"Ограничение или обязанность указаны в {positive.location} — «{positive.text}».",
                        "Уточните, какое условие должно действовать, и согласуйте редакцию.")
    if "waived" in present:
        row = next(row for row, state in positions if state == "waived")
        explanation = {
            "price_change": "Проект позволяет одной стороне менять цену без согласования с другой.",
            "confidentiality": "Договор допускает раскрытие сведений, подлежащих защите.",
            "act": ("В проекте для приёмки достаточно одной подписи. Проверьте требование о подписях сторон."
                    if re.search(r"односторонн|единоличн|достаточно .*подписи|(?:только|лишь|исключительно) "
                                 r"(?:исполнител|заказчик|одн)", row.normalized)
                    else "Проект допускает приёмку без обязательного акта."),
        }[code]
        if code == "confidentiality":
            # Для раскрытия сведений точнее цитировать прямое требование согласия.
            consent = next(((name, item) for name, item, state in rules if state == "required"
                            and re.search(r"без (?:\w+ ){0,3}согласия другой стороны", item.normalized)), None)
            if consent:
                name, rule = consent
                source = f"{name} · {rule.location}"
                form = "письменного " if "письменного согласия" in rule.normalized else ""
                suggestion = f"Стороны не раскрывают сведения третьим лицам без {form}согласия другой стороны."
            if _sharing_exception(row.normalized):
                explanation = "Исключение из запрета позволяет передавать сведения отдельным получателям."
        if code == "price_change" and any(_published_rate(part) for part in _STATEMENTS.split(row.normalized)):
            explanation = "Новые расценки одной стороны вступают в силу без отдельного согласования с другой."
        return _finding(data, code, "deviation", condition.title, row, source, rule.text,
                        explanation, suggestion)
    if code == "confidentiality" and "required" in present:
        required_by = next(((name, item) for name, item, state in rules
                            if state == "required" and len(_confidentiality_coverage(item.normalized)) == 2), None)
        covered = set().union(*(_confidentiality_coverage(item.normalized)
                                for item, state in positions if state == "required"))
        if required_by and len(covered) == 1:
            name, rule = required_by
            missing = "исполнителя" if "заказчик" in covered else "заказчика"
            return _finding(data, code, "deviation", "Конфиденциальность · обязательства сторон",
                            first, f"{name} · {rule.location}", rule.text,
                            f"Требование относится к обеим сторонам. Обязанность {missing} сохранять "
                            "конфиденциальность не подтверждена.", suggestion)
    if "required" not in present:
        return _finding(data, code, "clarify", f"{condition.title} · нужно уточнить", first,
                        source, rule.text, "В пункте не удалось однозначно подтвердить требование.",
                        "Сверьте формулировку с источником и уточните обязательства сторон.")
    return None


def exception_signal(code: str, text: str):
    """Один и тот же признак используется при отборе фрагмента и проверке ответа."""
    if code == "payment":
        if (_after_act(text) and _is_numeric_clause("payment", text)
                and re.search(r"счет\w*|предоплат|аванс|накладн\w*|уведомлен\w*", text)):
            return "trigger", "other", ""
        return None
    signal = {
        "price_change": ("pricing", "unilateral",
            r"уведом\w*|извещ\w*|решени\w* исполнителя|прейскурант\w*|публикац\w*|нов\w* тариф",
            "Проверьте, может ли одна сторона изменить цену одним уведомлением или сменой тарифа."),
        "confidentiality": ("privacy", "exception",
            r"кроме|исключени\w*|за исключением|не каса\w*|не охватыва\w*|не связан\w*|партнер\w*|субподрядчик\w*|аффилирован\w*",
            "Уточните, на кого распространяется исключение и чьё согласие нужно для передачи сведений."),
        "act": ("document", "waived",
            r"вместо|заменя\w*|по запросу|счита\w* принят\w*|по умолчанию|молчани\w*",
            "Уточните, допускается ли приёмка без подписанного сторонами акта."),
    }.get(code)
    if not signal:
        return None
    key, label, pattern, action = signal
    if re.search(pattern, text) and _position(code, text) != "absent":
        return key, label, action
    return None


def _review_exception(data, code, hint, semantics, references):
    """Гипотеза модели может запросить проверку, но не закрыть замечание.

    Требуем три независимых признака — строку исходника, действующее требование
    и языковой маркер исключения. Текст правки или числа из модели не берём.
    """
    if not hint or not semantics:
        return None
    signal = exception_signal(code, hint.normalized)
    if not signal:
        return None
    key, label, action = signal
    if semantics.get(key) != label:
        return None
    if code == "payment":
        return _finding(data, code, "clarify", "Начало срока оплаты · нужно уточнить", hint,
                        _deal_label(code), str(data["deal"]["payment_days"]),
                        "Помимо подписания акта в пункте указано другое возможное основание для оплаты.",
                        "Уточните, какое событие запускает срок и что делать, если даты различаются.")
    for name, rule in references:
        if _position(code, rule.normalized) == "required":
            return _finding(data, code, "clarify", _CONDITIONS[code].title + " · возможная оговорка", hint,
                            f"{name} · {rule.location}", rule.text,
                            "Формулировка может ограничивать действие основного требования. Сверьте её с источником.",
                            action)
    return None


def _verify_quotes(data: dict, finding: dict, retrieval: Retriever) -> dict:
    """Сверяем обе цитаты и координаты с активной редакцией каждого входа."""
    row_text, quote = finding["quote"], finding["source_quote"]
    code = finding["code"]
    if row_text:
        valid_clause = row_text in data["contract"] and any(
            item.location == finding["location"] and item.text == row_text
            for item in retrieval.rows["contract"]
        )
    else:
        valid_clause = row_text == "" and finding["location"] == _missing_location(data["contract"], code)
    source, _, location = finding["source"].partition(" · ")
    if source == LABELS["deal"] and code in _NUMERIC:
        value = data["deal"].get(_NUMERIC[code][0])
        valid_source = finding["source"] == _deal_label(code) and quote == ("" if value is None else str(value))
    elif not quote:
        valid_source = (source == "Шаблон и регламент" and not location and
                        finding["kind"] == "clarify" and code in _CONDITIONS)
    else:
        valid_source = any(
            LABELS[key] == source and quote in data[key] and
            any(item.location == location and item.text == quote for item in retrieval.rows[key])
            for key in ("template", "policy")
        )
    if valid_source and valid_clause:
        return finding
    # Если основание нельзя воспроизвести, не выдаём первоначальное предложение.
    return _finding(data, finding["code"], "clarify", "Требуется проверка основания", None,
                    "Материалы проверки", "", "Не удалось подтвердить точную цитату или её источник.",
                    "Сверьте условие с актуальными документами и параметрами сделки.")


def clarify_candidate(data, issue, hints):
    """Показываем возможный эквивалент пропущенного условия, оставляя решение человеку."""
    code = issue["code"]
    retrieval = Retriever(data)
    row = _hint(retrieval.rows["contract"], hints, code)
    if not row or issue["kind"] != "missing" or code not in _NUMERIC:
        return issue
    title = _NUMERIC[code][1]
    question = _finding(data, code, "clarify", f"{title} · нужно уточнить", row,
                        issue["source"], issue["source_quote"],
                        "Возможное условие сформулировано иначе. Значение совпадает с карточкой сделки.",
                        "Сверьте смысл пункта с параметрами сделки и подтвердите применимость условия.")
    return _verify_quotes(data, question, retrieval)


def analyze(data: dict, hints: dict | None = None) -> list[dict]:
    """По одному замечанию на условие. Результат всегда требует решения сотрудника."""
    from . import flexible
    if flexible.enabled(data):
        return flexible.analyze(data, hints)
    retrieval = Retriever(data)
    hints = hints if isinstance(hints, dict) else {}
    findings = []
    for code in (*_NUMERIC, *_CONDITIONS):
        check = _numeric_finding if code in _NUMERIC else _condition_finding
        rows = retrieval.prioritized(code, "contract")
        references = [(LABELS[key], row)
                      for key in ("template", "policy") for row in retrieval.prioritized(code, key)]
        hint = _hint(rows, hints, code)
        finding = check(data, code, rows, references, hint)
        if not finding:
            finding = _review_exception(data, code, hint, getattr(hints, "semantic", None), references)
        if finding:
            findings.append(_verify_quotes(data, finding, retrieval))
    return sorted(findings, key=classification.priority)
