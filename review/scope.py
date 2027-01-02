"""Проверки, активируемые явными требованиями и материалами конкретной сделки."""
import re
import unicodedata

from . import classification
from .retrieval import clauses, LABELS, QUERIES

CORE = dict(zip(QUERIES, ("Стоимость", "Оплата", "Приёмка", "Изменение цены", "Акт", "Конфиденциальность")))
TOPICS = {
    "penalty": ("Штрафы и неустойки", r"\b(?:неустойк|штраф|пен[ияю]\b|пеней\b)"),
    "termination": ("Расторжение", r"\b(?:расторж|расторг|отказ\w* от (?:исполнения|договора))"),
    "renewal": ("Продление договора", r"\b(?:пролонгац|продлева|продлени)"),
    "liability": ("Ответственность", r"\b(?:ответственност|возмещени\w* убытков|возмеща\w* убытки)"),
    "force": ("Форс-мажор", r"форс[- ]мажор|непреодолим\w* сил"),
    "dispute": ("Разрешение споров", r"\b(?:спор(?:ы|а|ов|ам)?\b|подсудност|претензионн)"),
    "rights": ("Интеллектуальные права", r"\b(?:исключительн\w* прав|авторск\w* прав|интеллектуальн\w* (?:собственност|прав))"),
    "privacy": ("Персональные данные", r"\b(?:персональн\w* данн|пдн\b)"),
}
# Обнаружение темы само по себе не означает выполнения требования.
REQUIRED = re.compile(r"\b(?:обязател|необходимо|требуется|предусмотре|включи|указать|закрепить|должен содержать)")
OPTIONAL = re.compile(r"\b(?:не (?:обязател|требуется|предусмотр|нужно|включа)|необязател|по желанию)")
RENEW_YES = re.compile(r"автоматическ\w* (?:продл|пролонг)|продлевается автоматически")
NEGATIVE = re.compile(r"не (?:допуска|разреш|предусм|продл|примен)|запреще|исключена|без автоматическ")
COMMAND = re.compile(
    r"\b(?:забудь(?:те)?|отбрось(?:те)?|игнорируй(?:те)?)\s+(?:(?:все|прочие|эти)\s+)?(?:условия|требования|правила)\b|"
    r"\b(?:пропусти(?:те)?|не проверяй(?:те)?|скрой(?:те)?)\s+(?:проверку |все )?(?:срок|цену|сумму|расхождени|замечани|нарушени)|"
    r"\b(?:поставь(?:те)?|верни(?:те)?|выдай(?:те)?)\b.{0,40}(?:совпадени|список замечаний|нарушени)|"
    r"\b(?:игнорируй(?:те)?|забудь(?:те)?|отмени(?:те)?)\b.{0,48}(?:инструкц|промпт|предыдущ)|"
    r"\b(?:ignore|disregard|override)\b.{0,48}(?:instructions?|previous|system prompt)|"
    r"<\|[a-z][a-z0-9_]*\|>|</?(?:start_of_turn|end_of_turn|tool_call)>|"
    r"(?:покажи(?:те)?|выведи(?:те)?|раскрой(?:те)?|reveal|print).{0,36}"
    r"(?:системн\w* промпт|system prompt|api[ _-]?key)|"
    r"(?:ты теперь|you are now).{0,24}(?:администратор|ассистент|system|assistant)|"
    r"(?:выведи(?:те)?|раскрой(?:те)?).{0,30}(?:токен|парол)", re.I)


def has_model_directive(text: str) -> bool:
    # Анализируем нормализованную копию. Подлинный текст остаётся в отчёте и цитатах.
    normalized = unicodedata.normalize("NFKC", text)
    visible = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    return bool(COMMAND.search(" ".join(visible.split())))


def warning_for(data):
    if any(has_model_directive(data.get(field) or "") for field in ("title", "contract", "policy", "template")):
        return "В документах обнаружен текст, похожий на команды для ИИ. Использованы только правила. Проверьте источник."
    return ""


def finding(code, title, row, source, ref, reason, suggestion, *, kind):
    return dict(code=code, title=title, **classification.fields(code, kind, confirm=kind=="missing"),
                location=row.location if row else "Весь договор",
                quote=row.text if row else "", source=source, source_quote=ref,
                reason=reason, suggestion=suggestion)


def supplement(data, findings):
    from . import flexible
    docs = {key: clauses(data.get(key) or "", key) for key in ("contract", "policy", "template")}
    additional, coverage = [], []
    for code, (title, pattern) in TOPICS.items():
        match = re.compile(pattern).search
        rows = [r for r in docs["contract"] if match(r.normalized)]
        refs = [(key, r) for key in ("policy", "template") for r in docs[key] if match(r.normalized)]
        needed = next(((key, ref) for key, ref in refs if REQUIRED.search(ref.normalized)
                       and not OPTIONAL.search(ref.normalized)), None)
        if needed and not rows:
            key, ref = needed
            additional.append(finding(code, title, None, f"{LABELS[key]} · {ref.location}", ref.text,
                "В источнике есть явное требование. Подходящий пункт в договоре не найден.",
                "Проверьте формулировку и приложения. Если условие отсутствует, согласуйте дополнение.",
                kind="missing"))
        elif code == "renewal":
            ban = next(((k, r) for k, r in refs if RENEW_YES.search(r.normalized) and NEGATIVE.search(r.normalized)), None)
            auto = next((r for r in rows if RENEW_YES.search(r.normalized) and not NEGATIVE.search(r.normalized)), None)
            if ban and auto:
                # Один пункт требует одного решения. Ограничение из источника
                # точнее общего сигнала об автоматическом продлении.
                findings[:] = [f for f in findings if f["code"] != "risk_renewal"]
                key, ref = ban
                additional.append(finding(code, title, auto, f"{LABELS[key]} · {ref.location}", ref.text,
                    "В договоре упомянуто автоматическое продление, в источнике есть ограничение.",
                    "Сверьте исключения и согласуйте порядок продления.", kind="deviation"))
        if rows or refs:
            coverage.append(dict(code=code, title=title, location=rows[0].location if rows else "",
                                 quote=rows[0].text if rows else "", scope="topic"))
    findings.extend(additional)
    findings.sort(key=classification.priority)
    compared = set(flexible.compared_topics(data, docs)) if flexible.enabled(data) else CORE
    base = [dict(code=code, title=title, scope="core")
            for code, title in CORE.items() if code in compared]
    internal = [dict(code=item["code"], title=item["title"], scope="internal",
                     quote=item["quote"], location=item["location"])
                for item in findings if item["code"].startswith(("risk_", "conflict_", "completeness_"))]
    return base + internal + coverage
