"""Локальный разбор одного снимка договора по запросу сотрудника."""
import re
from threading import BoundedSemaphore
from flask import abort, jsonify, request

from . import llm
from .retrieval import Retriever, LABELS
from .scope import has_model_directive, warning_for
from .validation import _text, _object

_LIMIT = BoundedSemaphore(2)
MISSING = "Для уверенного ответа не хватает данных. Уточните вопрос или укажите номер пункта."
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
RISK = re.compile(r"риск|замечан|отклонен|расхожд|исправ|правк|наруш",re.I)


def _grounded(candidate, passages):
    if not isinstance(candidate,dict) or set(candidate) != {"source", "answer"}:
        return None
    index, text = candidate.get("source"), candidate.get("answer")
    if type(index) is not int or not 1<=index<=len(passages):
        return None
    if not isinstance(text,str) or not re.search("[А-Яа-яЁё]",text) or len(text)>1200 or has_model_directive(text):
        return None
    if re.search(r"https?://|<\||я согласовал|договор (?:уже )?согласован",text,re.I):
        return None
    row = passages[index-1]
    numbers = set(NUMBER.findall(row["quote"]+" "+row["location"]))
    if not set(NUMBER.findall(text)).issubset(numbers):
        return None
    # Число может совпадать, хотя событие, единица или запрет подменены.
    quote = row["quote"].lower().replace("ё", "е")
    claim = text.lower().replace("ё", "е")
    for pattern in (
        r"\bсчет(?:а|у|ом|е)?\b", r"\bакт(?:а|у|ом|е)?\b", r"\bподписан",
        r"\bвыставлен", r"\bполучен", r"\bпоступлен", r"\bотгруз",
        r"\bкалендарн", r"\bрабоч", r"\bбанковск", r"\bмесяц", r"\bнедел",
        r"\b(?:оплат|оплач|платеж)", r"\b(?:руб|rub)|₽",
    ):
        if re.search(pattern, claim) and not re.search(pattern, quote):
            return None
    # Для прав и запретов требуем дословный фрагмент с исходной модальностью.
    if re.search(r"\b(?:запрещ|разреш|допуск|вправе|может|можно|нельзя|не\b|обязан)", claim + " " + quote):
        if claim.strip(" .") != re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", quote).strip(" ."):
            return None
    return text.strip(), index-1


def _legal_answer(report, question):
    """Ищем в зафиксированных основаниях, без загрузки актуальной подборки поверх старого отчёта."""
    items = [f for f in report["findings"] if f.get("law_url") and f["status"] != "dismissed"]
    articles = set(re.findall(r"(?<!\d)\d{2,4}(?!\d)", question))
    if articles:
        items = [f for f in items if articles.intersection(NUMBER.findall(f["source"]))]
    if not items:
        return dict(answer="В этом отчёте нет подходящих правовых замечаний. Это не подтверждает соответствие закону.",
                    sources=[], method="report")
    words = {w[:5] for w in re.findall("[а-яё]{5,}", question.lower())}
    def rank(f):
        corpus = " ".join((f["title"], f["source"], f["quote"], f["source_quote"])).lower()
        return sum(w in corpus for w in words)
    items.sort(key=rank, reverse=True)
    sources, rows = [], []
    for f in items[:3]:
        rows.append(f["title"]+" · "+f["source"]+". "+f["reason"]+" "+f["suggestion"])
        sources.extend([dict(source="Договор",location=f["location"],quote=f["quote"]),
                        dict(source="Норма РФ",location=f["source"],quote=f["source_quote"],url=f["law_url"])])
    # Модель может выбрать только дословную цитату. Реквизиты нормы и рекомендацию она не формирует.
    if llm.available() and not warning_for(report["inputs"]) and not any(has_model_directive(s["quote"]) for s in sources):
        passages = [dict(id=i,source=s["source"],location=s["location"],quote=s["quote"]) for i,s in enumerate(sources,1)]
        reply = _grounded(llm.explain(question,passages),sources)
        if reply:
            quote, index = reply
            if len(quote) >= 16 and quote.strip(" .") == sources[index]["quote"].strip(" ."):
                first = index // 2
                return dict(answer=rows[first],method="local",sources=sources[first*2:first*2+2])
    return dict(answer="\n\n".join(rows),sources=sources,method="report")


def answer(report, question):
    data = report["inputs"]
    if has_model_directive(question):
        return dict(answer="Задайте вопрос об условиях договора.", sources=[], method="rules")
    if re.search(r"правов|законодател|норм[аы]? (?:права|рф)|стать[яиею]|гк рф|тк рф|[0-9]-фз", question, re.I):
        return _legal_answer(report,question)
    if RISK.search(question) and report["findings"]:
        chosen = [f for f in report["findings"] if f["status"]!="dismissed"]
        if re.search("денеж|финанс|оплат|цен[аеы]|стоимост",question,re.I):
            chosen = [f for f in chosen if f["code"] in ("payment","amount","price_change","penalty","rule_advance")]
        if chosen:
            sources = []
            lines = []
            for item in chosen[:8]:
                if item["quote"]:
                    sources.append(dict(location=item["location"],quote=item["quote"],source="Договор"))
                if item["source_quote"]:
                    sources.append(dict(location=item["source"],quote=item["source_quote"],source="Основание"))
                lines.append(item["title"]+" — "+item["reason"]+" "+(item["edited_suggestion"] or item["suggestion"]))
            return dict(method="report",answer="\n\n".join(lines),sources=sources)
    index = Retriever(data)
    parts = [q.strip() for q in re.split(r"[?;\n]|,\s*а\s+|\s+и\s+(?=как|что|когда|можно|где|како)",question,flags=re.I) if q.strip()][:3]
    if not parts:
        return dict(method="search", answer=MISSING,sources=[])
    # Показываем сам пункт договора первым, если источник не указан явно.
    explicit = re.search("регламент|шаблон|сделк",question,re.I)
    ranked = index.search_many(parts,4,None if explicit else "contract")
    sources = []
    for group in zip(*[rows + [None]*(4-len(rows)) for rows in ranked]):
        for hit in group:
            if not hit or not hit.text.strip():
                continue
            row = dict(source=LABELS[hit.source],location=hit.location,quote=hit.text)
            if row not in sources:
                sources.append(row)
    sources=sources[:5]
    if not sources:
        return dict(method="search",answer=MISSING,sources=[])
    if warning_for(data) or any(has_model_directive(row["quote"]) for row in sources):
        return dict(method="search", answer="В материалах есть текст, похожий на команды для ИИ. Сверьте найденные фрагменты.", sources=sources)
    if llm.available():
        context = [dict(id=i,**row) for i,row in enumerate(sources,1)]
        response = _grounded(llm.explain(question,context),sources)
        if response:
            # Модель указывает ровно один пункт. Остальные результаты поиска
            # не проверялись как основания этого ответа.
            text, selected = response
            return dict(answer=text,method="local",sources=[sources[selected]])
    return dict(method="search",answer="Проверьте найденные фрагменты. "+MISSING,sources=sources)


def install(app, find_report):
    @app.post("/api/reports/<report_id>/questions")
    def ask(report_id):
        payload=_object(request.get_json(),{"question"})
        question=_text(payload["question"],"Вопрос",500)
        report=find_report(report_id)
        if not _LIMIT.acquire(blocking=False):
            abort(429,"Подождите завершения текущего запроса.")
        try:
            result=answer(report,question)
            find_report(report_id)
            return jsonify(result)
        finally:
            _LIMIT.release()
