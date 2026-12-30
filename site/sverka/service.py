"""Публичный контур. Принимаем только идентификатор комплекта и три числа."""
import hashlib
import json
import re
from pathlib import Path

from .classification import KIND_LABELS, RISK_LABELS
from .engine import analyze
from .retrieval import clauses

DATA = Path(__file__).resolve().parents[1] / "data"
LIMITS = {"amount": 999_999_999, "payment_days": 365, "acceptance_days": 365}
FIELDS = {"amount": "Стоимость услуг, ₽", "payment_days": "Оплата после подписания акта, кал. дн.",
          "acceptance_days": "Приёмка с получения результата, кал. дн."}
TOPICS = {"amount": "Стоимость", "payment": "Оплата", "price_change": "Изменение цены",
          "acceptance": "Приёмка", "act": "Акт", "confidentiality": "Конфиденциальность"}
SUMMARY = {
    "revise": "Вернуть на доработку",
    "clarify": "Запросить уточнение",
    "ready": "Можно передать на согласование",
}


class InputError(ValueError):
    """Сообщение без содержимого пользовательского запроса."""


class Pointers(dict):
    """Проверяем актуальность источников и допустимость ссылок до использования ИИ."""

    def __init__(self, doc, record):
        texts = [doc[key] for key in ("contract", "template", "policy")]
        digest = hashlib.sha256(json.dumps(texts, ensure_ascii=False).encode()).hexdigest()
        if record["sha256"] != digest or record["model"] != "qwen3.5-4b":
            raise ValueError("Разметка другой редакции")
        rows = {r.text for r in clauses(doc["contract"])}
        if not record["hints"] or not set(record["hints"].values()) <= rows:
            raise ValueError("Ссылка за пределами проекта")
        super().__init__(record["hints"])
        self.semantic = record["semantic"]


def catalog():
    documents = {}
    for path in sorted(DATA.glob("[0-9][0-9].json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        company = re.search("ООО «[^»]+»", doc["contract"])[0]
        documents[path.stem] = {**doc, "id": path.stem, "label": company}
    return documents


DOCUMENTS = catalog()


def validate(payload):
    if not isinstance(payload, dict) or set(payload) != {"document", "deal"}:
        raise InputError("Выберите комплект и укажите параметры сделки.")
    key, deal = payload["document"], payload["deal"]
    if not isinstance(key, str) or key not in DOCUMENTS:
        raise InputError("Выберите договор из списка.")
    if not isinstance(deal, dict) or deal.keys() != LIMITS.keys():
        raise InputError("Для неизвестного параметра оставьте поле пустым.")
    for name, limit in LIMITS.items():
        value = deal[name]
        if value is not None and (type(value) is not int or not 1 <= value <= limit):
            upper = f"{limit:,}".replace(",", " ")
            raise InputError(f"{FIELDS[name]} — введите целое число от 1 до {upper}.")
    return key, deal


def protocol(doc, findings, summary, pointers):
    lines = ["СВЕРКА  /  Протокол первичной проверки", doc["title"], doc["label"],
             doc["template"].splitlines()[0], doc["policy"].splitlines()[0], "", "ПАРАМЕТРЫ СДЕЛКИ"]
    for key, title in FIELDS.items():
        value = doc["deal"][key]
        lines.append(f"{title} — {value if value is not None else 'нет данных'}")
    lines += ["", f"Рекомендация — {summary}", f"Замечаний — {len(findings)}",
              "Область проверки — сумма, оплата, изменение цены, приёмка, акт и конфиденциальность."]
    for number, item in enumerate(findings, 1):
        lines.extend([
            "", f"{number}. {item['title']}  /  {RISK_LABELS[item['risk']]}",
            f"{KIND_LABELS[item['kind']]} · {item['location']}",
            item["quote"] or "Пункт не найден в тексте проекта.",
            f"{item['source']} — {item['source_quote'] or 'нет данных'}",
            item["reason"], "Предложение — " + item["suggestion"],
        ])
    lines += ["", "НАВИГАЦИЯ ПО ПРОЕКТУ · указатели Qwen3.5-4B"]
    locations = {r.text: r.location for r in clauses(doc["contract"])}
    for key, title in TOPICS.items():
        location = locations.get(pointers.get(key), "модель не указала пункт")
        lines.append(f"{title} — {location}")
    lines += ["", "Учебный комплект. Передача на согласование требует отдельного действия сотрудника."]
    return "\n".join(lines)


def review(payload):
    key, deal = validate(payload)
    doc = {**DOCUMENTS[key], "deal": deal}
    record = json.loads((DATA / "hints.json").read_text(encoding="utf-8"))[key]
    pointers = Pointers(doc, record)
    findings = analyze(doc, pointers)
    if any(item["severity"] == "clarify" for item in findings):
        status = "clarify"
    elif findings:
        status = "revise"
    else:
        status = "ready"
    summary = SUMMARY[status]
    return {"document": key, "deal": deal, "status": status, "summary": summary,
            "findings": findings, "protocol": protocol(doc, findings, summary, pointers),
            "index": {"model": record["model"], "sha256": record["sha256"],
                      "pointers": len(pointers)}}
