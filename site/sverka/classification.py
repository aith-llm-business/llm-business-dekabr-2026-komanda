"""Вид замечания и приоритет проверки. Решение по договору принимает сотрудник."""

KIND_LABELS = {
    "deviation": "Несоответствие",
    "missing": "Отсутствует обязательное условие",
    "conflict": "Противоречие",
    "clarify": "Нужно уточнить",
}
RISK_LABELS = {"high": "Высокий риск", "medium": "Средний риск", "low": "Низкий риск"}

# Это приоритет ручной проверки по теме, а не оценка вероятности убытка.
# Смена формулировки с явного нарушения на спорное условие не снижает риск.
RISK_BY_CODE = {
    "amount": "high", "payment": "high", "price_change": "high",
    "acceptance": "medium", "act": "medium", "confidentiality": "medium",
    "penalty": "medium", "termination": "medium", "renewal": "medium",
    "liability": "medium", "rights": "medium", "privacy": "medium",
    "force": "low", "dispute": "low",
    "max_price": "high", "min_payment": "high", "max_payment": "high",
    "max_advance": "high", "max_acceptance": "medium",
}
_PRIORITY = {"high": 0, "medium": 1, "low": 2}


def fields(code: str, kind: str, *, confirm: bool = False) -> dict:
    """Сохраняем также прежний сигнал для старых клиентов и сравнения замеров."""
    if kind not in KIND_LABELS:
        raise ValueError("Неизвестный тип замечания")
    risk = RISK_BY_CODE[code.removeprefix("rule_")]
    # В старом формате clarify означало необходимость спросить сотрудника.
    # Например, при отсутствии срока уточняем его, не подставляя срок за него.
    legacy = "medium" if code.startswith("rule_") else risk
    if confirm or kind in {"conflict", "clarify"}:
        legacy = "clarify"
    return {"kind": kind, "risk": risk, "severity": legacy}


def priority(item: dict) -> int:
    return _PRIORITY[item["risk"]]


def kind_of(item: dict) -> str | None:
    """Исторические снимки не переразмечаем по заголовкам или по новой политике."""
    kind = item.get("kind")
    return kind if kind in KIND_LABELS else None


def risk_of(item: dict) -> str | None:
    risk = item.get("risk", item.get("severity"))
    return risk if risk in RISK_LABELS else None
