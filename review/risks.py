"""Наблюдения по тексту договора. Не подменяют требования компании и правовые нормы."""

import re

from . import classification, scope


TITLES = {
    "risk_price_change": "Одностороннее изменение цены",
    "risk_advance": "Полная предоплата",
    "risk_silent": "Приёмка без явного подтверждения",
    "risk_dependency": "Оплата зависит от третьего лица",
    "risk_liability": "Ответственность без ограничения суммы",
    "risk_penalty": "Неустойка за каждый день",
    "risk_disclosure": "Доступ третьих лиц к закрытой информации",
    "risk_renewal": "Автоматическое продление",
    "risk_termination": "Отказ от договора без предупреждения",
    "completeness_blanks": "Незаполненные поля",
    "completeness_attachment": "Проверить комплект приложений",
    "completeness_subject": "Уточнить содержание услуг",
    "completeness_reference": "Ссылка на отсутствующий пункт",
    "completeness_details": "Проверьте реквизиты",
    "completeness_ambiguous": "Неопределённый срок исполнения",
    "completeness_fee": "Уточнить порядок расчётов",
    **{f"conflict_{code}": f"{title} · условия расходятся" for code, title in scope.CORE.items()},
}


def observation(code, topic, row, reason, action, *, other=None, kind="clarify"):
    """Обе ссылки берутся из разобранных пунктов без перефразирования текста."""
    evidence = other or row
    return dict(code=code, title=TITLES[code], **classification.fields(topic, kind),
                location=row.location, quote=row.text, source=f"Договор · {evidence.location}",
                source_quote=evidence.text, reason=reason, suggestion=action)


def _for(side, affected):
    return not affected or side == "both" or side == affected


_ADVANCE = re.compile(
    r"(?:аванс\w*|предоплат\w*|предварительн\w* оплат\w*)[^.;!?]{0,55}\b100\s*%"
    r"|(?:полная|полной|полную|стопроцентн\w*|100\s*[%‐-]\s*(?:н\w*)?) (?:предоплат|предварительн\w* оплат)"
    r"|\b100\s*%[^.;!?]{0,38}\b(?:авансом|предоплат\w*|до (?:начала|оказания))")
_SILENT = re.compile(
    r"(?:счита\w*|призна\w*) (?:\w+ ){0,3}принят\w*"
    r"|(?:приемка|акт) (?:\w+ ){0,3}автоматически|акт считается подписанным")
_SILENT_IF = re.compile(r"молчани|отсутстви|не (?:поступ|направ|представ|получ)|автоматически|без (?:ответ|подпис|замечан)|по истечени")
_DEPENDENCY = re.compile(
    r"\b(?:оплат|платеж|расчет|перечисл)[^.;!?]{0,90}\b(?:после|при условии|по мере|по факту|с момента) "
    r"(?:получения|поступления)[^.;!?]{0,65}(?:от (?:треть|клиент|конечн|инвестор|генеральн|заказчик)|финансирования)")
_UNLIMITED = re.compile(
    r"(?:размер |предел )?ответственност\w* (?:исполнителя |заказчика |сторон )?"
    r"(?:не ограничен|не ограничива|без ограничени)|неограниченн\w* (?:имущественн\w* )?ответственност")
_DAILY_FINE = re.compile(r"\b(?:пен[ияю]|неустойк|штраф)[^;!?\n]{0,170}(?:за (?:каждый|один) (?:календарный |рабочий )?день|ежедневно|в день)")
_DISCLOSURE = re.compile(
    r"(?:переда|разглаша|раскрыва|раскрыть)[^;.!?]{0,100}(?:конфиденциальн\w* (?:данн|сведени|информаци)|коммерческ\w* тайн)"
    r"[^;.!?]{0,100}без (?:письменн\w* |предварительн\w* ){0,2}согласи")
_END = re.compile(r"расторг|отказ\w* от (?:исполнения|договора)")
_NO_NOTICE = re.compile(r"без (?:предварительн\w* |письменн\w* ){0,2}(?:предупреждени|уведомлени)")
_DENIED = re.compile(r"\b(?:не (?:может|вправе|допуска|разреш|предусм|применя|счита|требу|продлева)|исключен|запреще|нельзя)")
_PARTY = re.compile(r"\b(заказчик|исполнитель|заказчика|исполнителя)\b")
_BLANK = re.compile(r"\[(?:сумма|укажите|указать|вставьте|заполнить|вписать|стоимость|цена|срок|наименование|дата|предмет)[^\]]{0,85}\]|"
                    r"\{\{[^{}]{1,90}\}\}|_{2,}\s*(?:руб|₽|%|дн|календарн|рабоч|года|20\d\d|месяц)")
_ANNEX = re.compile(r"\b(?:приложени|спецификаци|дополнительн\w* соглашени)")
_SERVICES = re.compile(r"\b(?:оказани[еяю] (?:\w+ ){0,3}услуг|обязуется оказать (?:\w+ ){0,4}услуг)")
_UNPAID = re.compile(r"\b(?:безвозмездн|бесплатн|не (?:предусматривает|предполагает) оплат|"
                     r"оплата (?:услуг )?не (?:взимается|предусмотрена|требуется)|соглашение о (?:неразглашении|конфиденциальности)|nda\b)")
_SERVICE_SUBJECT = re.compile(
    r"\b(?:предмет|перечень|состав|объем|описание|виды|содержание) (?:\w+ ){0,3}услуг|"
    r"(?:оказать|оказывать|оказани[еяю]) (?!заказчику услуги\b)(?:\w+ ){1,4}услуг|"
    r"\bуслуг\w* (?:по |состоят|заключаются|включают|в соответствии|согласно)|исполнитель обязуется (?!оказать|оказывать)")
_FINANCE = re.compile(r"\b(?:оплач|оплат|расчет|аванс|выплач|платеж|вознагражден|тариф|счет|расценк|стоимость услуг|цен[ауы] (?:услуг|договора))")


def _affected(text, *, obligation=False):
    """Автора права и носителя обязанности различаем только при явной роли."""
    match = _PARTY.search(text)
    if not match:
        return None
    customer = match[1].startswith("заказчик")
    return "customer" if customer == obligation else "provider"


def commercial(rows, side, positions, reported):
    out = {}

    def add(key, topic, row, reason, action, affected=None):
        code = "risk_" + key
        if _for(side, affected) and code not in out:
            out[code] = observation(code, topic, row, reason, action)

    for row in rows:
        # Разделяем соседние предложения, но сохраняем исходный пункт для проверки.
        for text in re.split(r"(?<=[!?;]) |(?<=[а-я]\.) (?=[а-я])", row.normalized):
            if _DENIED.search(text):
                continue
            if _ADVANCE.search(text) and not re.search(r"\b(?:до|менее|не более) 100|не 100|возврат\w* аванс", text):
                add("advance", "payment", row,
                    "До приёмки результата заказчик может перечислить всю сумму.",
                    "Проверьте сроки возврата аванса и возможность оплаты по этапам.", "customer")
            if _SILENT.search(text) and _SILENT_IF.search(text):
                add("silent", "acceptance", row,
                    "Результат могут принять без отдельного подтверждения заказчика.",
                    "Сверьте срок для возражений, канал доставки результата и порядок фиксации замечаний.", "customer")
            if _DEPENDENCY.search(text):
                add("dependency", "payment", row,
                    "Срок расчёта может зависеть от события, которое исполнитель не контролирует.",
                    "Проверьте, определён ли предельный срок оплаты независимо от поступления средств.", "provider")
            if _DAILY_FINE.search(text):
                add("penalty", "penalty", row,
                    "Сумма санкции может расти с каждым днём просрочки.",
                    "Проверьте ставку, базу расчёта, момент начала начисления и общий предел.",
                    _affected(text, obligation=True))
            if _DISCLOSURE.search(text) and "confidentiality" not in reported:
                add("disclosure", "confidentiality", row,
                    "Пункт допускает раскрытие сведений без отдельного согласия.",
                    "Уточните круг получателей, основания передачи и обязанность соблюдать режим доступа.",
                    _affected(text))
            if _UNLIMITED.search(text):
                add("liability", "liability", row,
                    "Формулировка допускает взыскание без согласованного денежного предела.",
                    "Уточните применимые исключения и допустимый предел ответственности.", _affected(text, obligation=True))
            if scope.RENEW_YES.search(text) and not scope.NEGATIVE.search(text) and "renewal" not in reported:
                add("renewal", "renewal", row,
                    "Обязательства могут продолжиться без подписания нового документа.",
                    "Проверьте срок продления, дату и способ уведомления об отказе.")
            if _END.search(text) and _NO_NOTICE.search(text):
                add("termination", "termination", row,
                    "Другой участник может прекратить договор без времени на подготовку.",
                    "Проверьте, как оплачиваются уже выполненные работы и возвращаются авансы.", _affected(text))
    if "price_change" not in reported and "conflict_price_change" not in reported:
        for row, state in positions.get("price_change", ()):
            if state == "waived":
                add("price_change", "price_change", row,
                    "Цена может измениться без отдельного согласия другой стороны.",
                    "Проверьте основания пересмотра, предел изменения и право отказаться от новых условий.",
                    _affected(row.normalized))
    return list(out.values())


_POINT = re.compile(
    r"\b(?:п\.|пункт(?:е|а|у|ом)?)\s*№?\s*(\d{1,5}(?:\.\d{1,5})+)"
    r"(?!\d|\.\d)(?!\s*(?:ст\.|стать|приложени|регламент|инструкци|исходн|гк\b|фз\b))")
_ANCHOR = re.compile(r"(?im)^[ \t]*(?:п\.\s*)?(\d+(?:\.\d+)+)[.)]?(?=\s|$)")
_VAGUE = re.compile(
    r"(?:в (?:разумн\w*|кратчайш\w*|приемлем\w*) срок|по мере возможности|при первой возможности)"
    r"(?![^;.!?]{0,60}(?:не более|не позднее|дней|часов))")
_DETAILS = re.compile(
    r"\b(?:инн|кпп|огрн|бик|расчетный счет|наименование сторон[ы]?|юридический адрес)\b"
    r"\s*[:№—-]?\s*(?:_{2,}|\.{3,}|\[\s*\]|\((?:указать|вписать)[^)]{0,80}\))")
_PAID = re.compile(r"\b(?:возмездн\w* (?:договор|оказани|услуг)|услуги (?:носят )?платны|на возмездной основе)")


def _missing_point(rows, text):
    present = set(_ANCHOR.findall(text))
    present.update(row.location[3:] for row in rows if row.location.startswith("п. "))
    for row in rows:
        for match in _POINT.finditer(row.normalized):
            if match[1] not in present:
                return observation("completeness_reference", "act", row,
                    f"В загруженном тексте не удалось найти пункт {match[1]}.",
                    "Сверьте номер пункта и убедитесь, что все части документа приложены.")


def completeness(rows, kind, text, findings):
    if not rows:
        return []
    out = []
    blank = next((r for r in rows if _BLANK.search(r.normalized)), None)
    if blank:
        out.append(observation("completeness_blanks", "act", blank,
                   "В тексте остались поля, похожие на незаполненные условия.",
                   "Замените соответствующие поля согласованными данными и проверьте остальные заполнители."))
    details = next((r for r in rows if _DETAILS.search(r.normalized)), None)
    if details and details != blank:
        out.append(observation("completeness_details", "act", details,
                   "Вместо реквизитов стороны оставлено незаполненное поле.",
                   "Запросите актуальные сведения и сверьте их с карточкой контрагента."))
    vague = next((r for r in rows if _VAGUE.search(r.normalized)), None)
    if vague:
        out.append(observation("completeness_ambiguous", "acceptance", vague,
                   "В пункте нет однозначной даты или длительности исполнения.",
                   "Проверьте, определён ли срок в другом пункте. Если нет, согласуйте событие и длительность."))
    if issue := _missing_point(rows, text):
        out.append(issue)
    annex = next((r for r in rows if _ANNEX.search(r.normalized)), None)
    if annex:
        from .intake_check import references, reference_keys
        missing = references(text)
        if missing:
            wanted = set(missing)
            anchor = next((r for r in rows if wanted.intersection(reference_keys(r.text))), annex)
            message = "В тексте не удалось подтвердить наличие разделов — " + ", ".join(missing[:4]) + "."
            other = next((i for i in findings if i["kind"] == "clarify" and i["quote"] == anchor.text), None)
            if other:
                other["reason"] += " " + message
            else:
                out.append(observation("completeness_attachment", "act", anchor, message,
                           "Сверьте номера, приложите тексты при наличии или проверьте их отдельно."))
    service = next((r for r in rows if _SERVICES.search(r.normalized)), None)
    if kind == "other" or kind == "unknown" and not service:
        return out
    anchor = service or rows[0]
    if not annex and not blank and not any(_SERVICE_SUBJECT.search(r.normalized)
                                          or _SERVICE_SUBJECT.search(r.section.casefold())
                                          or re.search(r"предмет|задание|содержание работ", r.section, re.I)
                                          or re.search(r"исполнитель (?:оказывает (?:услуги по )?\w+ |\w+ет )", r.normalized)
                                          for r in rows):
        out.append(observation("completeness_subject", "act", anchor,
                   "В тексте не удалось уверенно определить состав услуг.",
                   "Сверьте перечень услуг и ожидаемый результат с описанием задания или приложением."))
    # Отсутствие оплаты само по себе не является недостатком договора.
    covered = {item["code"] for item in findings}
    if (any(_PAID.search(r.normalized) for r in rows)
            and not covered.intersection({"amount", "payment"}) and not annex and not blank and
            not any(_UNPAID.search(r.normalized) or _FINANCE.search(r.normalized) for r in rows)):
        out.append(observation("completeness_fee", "payment", anchor,
                   "В тексте не найден понятный порядок расчётов. Услуги могут быть безвозмездными.",
                   "Уточните, предусмотрена ли оплата. Если да, проверьте способ расчёта и срок платежа."))
    return out
