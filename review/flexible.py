"""Проверки, для которых достаточно договора и явно предоставленных источников."""

from dataclasses import dataclass
from decimal import Decimal
import re

from . import classification, engine, risks
from .retrieval import Clause, DEAL_FIELDS, LABELS, Retriever


def enabled(data):
    """Старые полностью заполненные проверки воспроизводятся прежним алгоритмом."""
    deal = data.get("deal") or {}
    return ("options" in data or not data.get("template") or not data.get("policy")
            or any(deal.get(key) in (None, "") for key in DEAL_FIELDS))


_FREE = re.compile(
    r"\b(?:договор безвозмездного оказания услуг|безвозмездн\w* (?:оказани\w* )?услуг\w*|"
    r"услуги (?:по (?:настоящему )?договору )?(?:предоставляются |оказываются |будут оказаны )?"
    r"(?:на безвозмездной основе|безвозмездно|бесплатно)|оплата (?:услуг|по договору) не предусмотрена|"
    r"договор является безвозмездным)\b")
_FEE = re.compile(r"[₽€$]|\b(?:руб|rur|rub|тыс|млн|евро|доллар|eur|usd)")
_PERIOD = re.compile(r"\b(?:дн|день|сут|недел|месяц)")
_COLLATERAL = re.compile(
    r"\b(?:лимит|предел|ответственност|неустойк|пен[ияе]|штраф|убытк|компенсаци|возмещени|обеспечени|гаранти|залог)"
    r"|\b(?:за|в расчете на) (?:один |одну |кажд\w* )?(?:час|день|месяц|единиц|этап)")
_PHASE = re.compile(r"\b(?:аванс|предоплат|поэтапн|этап|транш|рассрочк|частичн|доплат|остат[ко]|дополнительн\w* услуг)")
_MAX = re.compile(r"\b(?:не (?:более|выше|позднее|превыша|долж\w* превыша)|максим\w*|верхн\w* предел)")
_MIN = re.compile(r"\b(?:не (?:менее|ниже|ранее)|миним\w*|нижн\w* предел)")
_EXCEPTION = re.compile(r"\b(?:например|исключени|за исключением|альтернатив|если|в случае|при условии|при наличии|иное)")
_UNITS = {"кал": "календарных", "раб": "рабочих", "бан": "банковских", "": "без указания типа"}
_CONFLICT = (engine.CONFLICTING_AMOUNT, engine._CONFLICTING_DAYS)


@dataclass(frozen=True)
class Term:
    row: Clause
    text: str
    value: Decimal | None
    unit: str
    bound: str
    error: str

    def accepts(self, value):
        if self.bound == "max":
            return value <= self.value
        if self.bound == "min":
            return value >= self.value
        return value == self.value

    def display(self, code):
        if self.unit in ("руб", "кал"):
            return engine._display(self.value, code)
        return f"{self.value} дн. ({_UNITS[self.unit]})"


def _reading(code, row, text):
    upper, lower = _MAX.search(text), _MIN.search(text)
    bound = "max" if upper else "min" if lower else ""
    normalized = (upper or lower).re.sub("", text) if bound else text
    value, error = engine._extract_number(code, normalized)
    unit = "руб" if code == "amount" else "кал"
    if error == engine._NON_CALENDAR:
        # Не приравниваем рабочие, банковские и календарные дни.
        day = engine._DAY.search(normalized)
        unit = (day["unit"] or "")[:3]
        value, error = Decimal(engine._as_days(day["number"])), ""
    return Term(row, text, value, unit, bound, error)


def _terms(code, rows):
    """Проверяем все пункты, включая конец текста. Не сравниваем санкции с ценой."""
    signal = _FEE if code == "amount" else _PERIOD
    for row in rows:
        if not signal.search(row.normalized):
            continue
        parts = engine._STATEMENTS.split(row.normalized) if code == "amount" else (row.normalized,)
        for part in parts:
            for text in engine._numeric_parts(code, part):
                if _COLLATERAL.search(text) or _PHASE.search(text):
                    continue
                yield _reading(code, row, text)


def _references(docs):
    return [(LABELS[key], row) for key in ("template", "policy") for row in docs[key]]


def _limits(code, references):
    for name, row in references:
        for term in _terms(code, [row]):
            if term.value is not None and not _EXCEPTION.search(term.text):
                yield name, term


def _gratuitous(rows):
    return next((row for row in rows if _FREE.search(row.normalized)
                 and not _EXCEPTION.search(row.normalized)
                 and not re.search(r"дополнительн|бонусн|пробн|первый месяц|сопутствующ", row.normalized)), None)


def _payment_basis(data, rows, refs, terms, limits, target, contradictions):
    """Бесплатная услуга не равна пропуску цены или выставленному нулю."""
    direct = _gratuitous(rows)
    free_source = next(((name, row) for name, row in refs if _gratuitous([row])), None)
    if not direct and not free_source:
        return None
    paid = next((term.row for term in terms if term.value and not term.bound and not _EXCEPTION.search(term.text)), None)
    basis = next(((name, limit.row) for name, limit in limits if limit.value and not limit.bound), None)
    reason = "Найдены признаки безвозмездного оказания услуг и указание на плату."
    advice = "Сверьте объём услуг и периоды. Уточните, к какой части договора относится оплата."
    if direct and target is not None:
        return engine._finding(data, "amount", "conflict", "Условия оплаты расходятся", direct,
                               engine._deal_label("amount"), str(target), reason, advice)
    if (free_source and (paid or target is not None or basis)) or (direct and basis):
        name, rule = free_source or basis
        clause = paid if free_source else direct
        if target is not None:
            reason += f" В параметрах сделки согласовано {engine._display(Decimal(target), 'amount')}."
        elif free_source and basis and not paid:
            reason += f" Плата предусмотрена в другом источнике ({basis[0]}, {basis[1].location})."
        return engine._finding(data, "amount", "conflict", "Условия оплаты расходятся", clause,
                               f"{name} · {rule.location}", rule.text, reason, advice)
    if direct and paid and contradictions:
        return risks.observation("conflict_amount", "amount", paid, reason, advice, other=direct, kind="conflict")
    if free_source and not direct:
        name, rule = free_source
        return engine._finding(data, "amount", "clarify", "Уточнить безвозмездность услуг", None,
                               f"{name} · {rule.location}", rule.text,
                               "Условие о безвозмездности в договоре не подтверждено.",
                               "Сверьте, применимо ли условие к этой сделке.")
    return None


def compared_topics(data, docs):
    """Отсутствие источника не должно выглядеть успешной сверкой с ним."""
    deal = data.get("deal") or {}
    refs = _references(docs)
    for code, (field, _) in engine._NUMERIC.items():
        if (deal.get(field) not in (None, "") or any(_limits(code, refs))
                or code == "amount" and any(_gratuitous([row]) for _, row in refs)):
            yield code
    for code in engine._CONDITIONS:
        if any(engine._position(code, row.normalized) != "absent" for _, row in refs):
            yield code


_TRIGGERS = (
    (re.compile(r"(?:после|со? (?:дня|даты|момента)|от даты) получения счета\b"), "получения счёта"),
    (re.compile(r"(?:после|со? (?:дня|даты|момента)|от даты) выставления счета\b"), "выставления счёта"),
    (re.compile(r"(?:после|со? (?:дня|даты|момента)|от даты) (?:завершения )?приемки\b"), "приёмки"),
)


def _payment_start(text):
    if engine._after_act(text):
        return "подписания акта"
    return next((name for pattern, name in _TRIGGERS if pattern.search(text)), "")


def _internal_numbers(code, terms):
    observed = {}
    for term in terms:
        if term.error in _CONFLICT:
            return risks.observation("conflict_" + code, code, term.row, term.error,
                                     "Сверьте запись цифрами и прописью и согласуйте одно значение.", kind="conflict")
        if term.value is None or term.bound or _EXCEPTION.search(term.text):
            continue
        previous = observed.setdefault(term.unit, term)
        if code == "payment":
            start = _payment_start(term.text)
            prior = _payment_start(previous.text)
            if start and prior and start != prior:
                return risks.observation("conflict_payment", code, term.row,
                    f"В одном пункте срок считают от {prior}, в другом — от {start}.",
                    "Сверьте этап оплаты, порядок подтверждения события и приоритет пунктов.",
                    other=previous.row, kind="clarify")
        if previous.value != term.value:
            return risks.observation("conflict_" + code, code, term.row,
                f"В {previous.row.location} указано {previous.display(code)}, "
                f"в {term.row.location} — {term.display(code)}.",
                "Проверьте, относятся ли оба пункта к одному обязательству. Уточните применимое значение.",
                other=previous.row, kind="conflict")


def _internal_condition(code, positions):
    previous = {}
    for row, state in positions:
        if _EXCEPTION.search(row.normalized):
            continue
        if state == "conflict":
            return risks.observation("conflict_" + code, code, row,
                "В одном пункте есть признаки разрешения и ограничения одного условия.",
                "Уточните применимость исключений и согласуйте формулировку.", kind="conflict")
        if state not in ("required", "waived"):
            continue
        previous.setdefault(state, row)
        if len(previous) == 2:
            other = previous["required" if state == "waived" else "waived"]
            return risks.observation("conflict_" + code, code, row,
                f"В {other.location} и {row.location} различаются требования по одному вопросу.",
                "Проверьте, распространяются ли положения на одну ситуацию и одних участников.",
                other=other, kind="conflict")


def _numeric_source(data, code, terms, limits, target):
    """Сопоставляем с точными значениями или пределами без фиктивной карточки сделки."""
    title = engine._NUMERIC[code][1]
    first = terms[0].row if terms else None
    constraints = {}
    for name, limit in limits:
        source = f"{name} · {limit.row.location}"
        if code == "payment" and target is not None and _payment_start(limit.text) not in ("", "подписания акта"):
            return engine._finding(data, code, "clarify", "Разные условия начала срока оплаты", first,
                source, limit.row.text, "В сделке срок указан от подписания акта, в источнике — от "
                + _payment_start(limit.text) + ".", "Уточните применимое событие и дату начала отсчёта.")
        if target is not None and limit.unit in ("руб", "кал") and not limit.accepts(target):
            return engine._finding(data, code, "conflict", title + " · источники расходятся", first,
                source, limit.row.text, f"В параметрах сделки указано {engine._display(Decimal(target), code)}. "
                "Значение не согласуется с указанным источником.",
                "Сверьте редакцию и уточните приоритет требований.")
        previous = constraints.setdefault(limit.unit, {})
        for old_name, old in previous.values():
            if old.bound == limit.bound and old.bound:
                continue
            if not old.accepts(limit.value) and not limit.accepts(old.value):
                return engine._finding(data, code, "conflict", title + " · источники расходятся", first,
                    source, limit.row.text, f"Другое требование ({old_name}, {old.row.location}) — «{old.row.text}».",
                    "Уточните действующее требование.")
        old = previous.get(limit.bound)
        if old is None or not limit.accepts(old[1].value):
            previous[limit.bound] = (name, limit)

    if target is not None or not limits:
        return None
    # Оставляем только самые строгие согласованные пределы. При тысячах
    # повторов требования не перемножаем все строки источника и договора.
    for name, ref in (item for group in constraints.values() for item in group.values()):
        source = f"{name} · {ref.row.location}"
        if not terms:
            return engine._finding(data, code, "clarify", title + " · проверьте условие", None,
                source, ref.row.text, "В договоре не удалось выделить значение для сравнения с источником.",
                "Проверьте приложения и укажите пункт, определяющий это условие.")
        for actual in terms:
            if (actual.value is None or actual.unit != ref.unit or actual.bound and actual.bound != ref.bound
                    or _EXCEPTION.search(actual.text)):
                return engine._finding(data, code, "clarify", title + " · нужно уточнить", actual.row,
                    source, ref.row.text, "Не удалось однозначно сопоставить значения и единицы измерения.",
                    "Проверьте способ расчёта и применимые условия.")
            if code == "payment" and _payment_start(ref.text) and _payment_start(ref.text) != _payment_start(actual.text):
                return engine._finding(data, code, "clarify", "Начало срока оплаты требует уточнения", actual.row,
                    source, ref.row.text, "Срок по источнику начинается от " + _payment_start(ref.text) +
                    ". В договоре такой отсчёт не подтверждён.", "Сверьте порядок исчисления срока оплаты.")
            if not ref.accepts(actual.value):
                return engine._finding(data, code, "deviation", title + " · расхождение", actual.row,
                    source, ref.row.text, f"В договоре указано {actual.display(code)}. "
                    "Значение отличается от требования источника.", "Проверьте и согласуйте значение с учётом источника.")


def analyze(data, hints=None):
    options = data.get("options") or {}
    deal = data.get("deal") or {}
    data = {**data, "deal": deal}
    hints = hints if isinstance(hints, dict) else {}
    retrieval = Retriever(data, index=False)
    rows = retrieval.rows["contract"]
    refs = _references(retrieval.rows)
    results, positions = [], {}
    for code in (*engine._NUMERIC, *engine._CONDITIONS):
        hint = engine._hint(rows, hints, code)
        finding = internal = None
        if code in engine._NUMERIC:
            target = deal.get(engine._NUMERIC[code][0])
            target = target if type(target) is int else None
            limits = list(_limits(code, refs))
            if (target is None and not limits and not options.get("contradictions", True)
                    and (code != "amount" or not refs)):
                continue
            terms = list(_terms(code, rows))
            if code == "amount":
                finding = _payment_basis(data, rows, refs, terms, limits, target, options.get("contradictions", True))
                if finding and finding["code"] == "conflict_amount":
                    results.append(finding)
                    continue
            if finding is None:
                finding = _numeric_source(data, code, terms, limits, target)
            if target is not None and not finding:
                if hint and (_COLLATERAL.search(hint.normalized) or _PHASE.search(hint.normalized)):
                    hint = None
                finding = engine._numeric_finding(data, code, rows, [], hint,
                    candidates=[(term.row, term.text) for term in terms])
                if not finding:
                    finding = engine._review_exception(data, code, hint, getattr(hints, "semantic", None), refs)
            if not finding and options.get("contradictions", True):
                internal = _internal_numbers(code, terms)
        else:
            positions[code] = [(row, state) for row in rows
                               if (state := engine._position(code, row.normalized, row == hint)) != "absent"]
            if any(engine._position(code, row.normalized) != "absent" for _, row in refs):
                finding = engine._condition_finding(data, code, rows, refs, hint)
                if not finding:
                    finding = engine._review_exception(data, code, hint, getattr(hints, "semantic", None), refs)
            if not finding and options.get("contradictions", True):
                internal = _internal_condition(code, positions[code])
        if finding:
            results.append(engine._verify_quotes(data, finding, retrieval))
        elif internal:
            results.append(internal)
    reported = {item["code"] for item in results}
    if options.get("risks", True):
        results.extend(risks.commercial(rows, options.get("side", "both"), positions, reported))
    if options.get("completeness", True):
        results.extend(risks.completeness(rows, options.get("kind", "unknown"), data["contract"], results))
    return sorted(results, key=classification.priority)
