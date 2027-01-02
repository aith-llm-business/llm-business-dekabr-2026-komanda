"""Выборочная локальная проверка спорных пунктов поверх полного прогона правил."""
import re
from time import perf_counter

from . import classification, engine, llm, scope
from .retrieval import clauses


def _elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


def _possibility(code, text):
    """Ищем альтернативное описание суммы или срока, даже если его пропустили правила."""
    if code == "amount":
        units = re.search(r"\b(?:руб\w*|тыс|млн|rub)\b|₽", text)
    else:
        units = re.search(r"\b(?:дн\w*|день|сут\w*|недел\w*|месяц\w*)\b", text)
    return bool(units and engine.numeric_hint_allowed(code, text))


def _plan(data, initial):
    """По одной причине на тему. Текст в этом плане остаётся только в памяти."""
    rows = clauses(data["contract"])
    by_code = {f["code"]: f for f in initial}
    topics, candidates = [], {}
    for code, title in scope.CORE.items():
        issue = by_code.get(code)
        if issue:
            if issue["kind"] == "clarify" and issue["source_quote"] and issue["quote"]:
                # Ссылка на отсутствующее приложение не даёт модели новых данных.
                if re.search(r"приложени|отдельн\w* соглашени|спецификаци", issue["quote"], re.I):
                    continue
                choices = [issue["quote"]]
                reason = "Правила не смогли однозначно истолковать формулировку."
            elif issue["kind"] == "missing" and code in ("amount", "payment", "acceptance"):
                choices = [row.text for row in rows if _possibility(code, row.normalized)]
                reason = "Условие может быть описано другими словами."
            else:
                # Обнаруженные расхождения и противоречия требуют решения сотрудника.
                continue
        else:
            if code not in ("payment", "price_change", "act", "confidentiality"):
                continue
            choices = [row.text for row in rows if engine.exception_signal(code, row.normalized)]
            reason = "В пункте есть признаки возможного исключения из правила."
        if choices:
            candidates[code] = list(dict.fromkeys(choices))[:3]
            topics.append(dict(code=code, title=title, reason=reason))

    # Первый фрагмент каждой темы имеет приоритет над дополнительными вариантами.
    fragments = list(dict.fromkeys(
        texts[i] for i in range(3) for texts in candidates.values() if i < len(texts)
    ))
    return topics, candidates, fragments


def _restrict(raw, candidates):
    """Указатель должен принадлежать этой теме. Побочные ответы модели не используем."""
    if not isinstance(raw, dict):
        raise RuntimeError("Некорректный ответ модели.")
    selected = {code: raw[code] for code, texts in candidates.items() if raw.get(code) in texts}
    return llm.Pointers(selected, getattr(raw, "semantic", {}))


def check(data):
    start = perf_counter()
    warning = scope.warning_for(data)
    initial = engine.analyze(data)
    topics, candidates, fragments = ([], {}, []) if warning else _plan(data, initial)
    note = dict(route="rules", topics=topics, changed=[], rules_ms=_elapsed(start), model_ms=0)
    meta = {"automatic": note}
    if warning:
        note.update(route="blocked", message="Из-за возможных команд в документах модель не запускалась.")
        return initial, {}, "rules", warning, meta
    if not topics:
        note["message"] = "Выбранные условия проверены по правилам. Дополнительный разбор с ИИ не потребовался."
        return initial, {}, "rules", "", meta

    started = perf_counter()
    try:
        # Передаём только целые фрагменты договора. Внешнего провайдера здесь нет.
        raw = llm.extract(fragments=fragments)
        hints = _restrict(raw, candidates)
    except RuntimeError:
        note.update(route="fallback", model_ms=_elapsed(started),
                    message="Дополнительный разбор с ИИ не завершён. Сохранены результаты правил.")
        return initial, {}, "fallback", "Локальная модель недоступна. Проверьте отмеченные условия вручную.", meta
    note.update(route="local", model_ms=_elapsed(started))
    info = meta["local_model"] = llm.diagnostics()
    if info.get("reserve"):
        warning = "Основная модель недоступна. Использована резервная локальная модель."

    # Проходим по исходным документам целиком. В частности, указание на один
    # пункт не может скрыть противоречащий пункт за пределами выборки модели.
    combined = {item["code"]: item for item in initial}
    if hints:
        checked = {item["code"]: item for item in engine.analyze(data, hints)}
        for code in hints:
            original = combined.get(code)
            revised = checked.get(code)
            if not revised and original:
                # Указатель модели сам по себе не снимает вопрос сотруднику.
                revised = engine.clarify_candidate(data, original, hints)
            if revised and revised != original:
                combined[code] = revised
                note["changed"].append(code)
    if note["changed"]:
        note["message"] = "После разбора с локальной моделью правила уточнили замечания. Сверьте их с источниками."
    elif not hints:
        note["message"] = "Локальная модель не выделила подходящих пунктов. Сохранены результаты правил."
    else:
        note["message"] = "Дополнительный разбор с локальной моделью не изменил замечания."
    return sorted(combined.values(), key=classification.priority), hints, "llm", warning, meta
