"""Проверка полей ввода для анализа, черновика и личной библиотеки."""
import re

from flask import abort

from . import documents

CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _object(value, keys: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        abort(400, "Проверьте состав полей. Обновите страницу и повторите попытку.")
    return value


def _text(value, label: str, limit: int, required: bool = True) -> str:
    if not isinstance(value, str) or required and not value.strip():
        abort(400, f"Заполните поле «{label}».")
    if len(value) > limit:
        abort(400, f"Сократите поле «{label}» до {limit} символов.")
    if CONTROL_CHARS.search(value):
        abort(400, f"В поле «{label}» есть нечитаемые символы.")
    return value.strip()


DEFAULT_OPTIONS = {
    "side": "both", "kind": "unknown", "legal": True, "risks": True,
    "contradictions": True, "completeness": True,
}


def _inputs(raw, *, draft=False) -> dict:
    if not isinstance(raw, dict) or "contract" not in raw:
        abort(400, "Добавьте договор.")
    keys = {"title", "contract", "template", "policy", "deal"}
    if "options" in raw:
        keys.add("options")
    data = _object({"title": "", "template": "", "policy": "", "deal": {}, **raw}, keys)
    for field, label in (("title", "Название"), ("contract", "Договор"),
                         ("template", "Шаблон"), ("policy", "Регламент")):
        limit = 180 if field == "title" else documents.MAX_CHARS
        value = _text(data[field], label, limit, required=not draft and (field == "contract" or field == "title" and "title" in raw))
        if draft:
            continue
        if field != "title" and value and not any(char.isalpha() for char in value):
            abort(400, f"Для поля «{label}» нужен читаемый текст.")
        data[field] = value
    if not draft and not data["title"]:
        data["title"] = data["contract"].splitlines()[0][:180].strip()
    if not isinstance(data["deal"], dict):
        abort(400, "Проверьте параметры сделки.")
    names = {"amount", "payment_days", "acceptance_days"}
    if draft and any(value is None for value in data["deal"].values()):
        abort(400, "Для пустого поля черновика передайте пустую строку.")
    deal = _object({**dict.fromkeys(names), **data["deal"]}, names)
    data["deal"] = deal
    for field, label, maximum in (
        ("amount", "Стоимость услуг", 9_999_999_999_999),
        ("payment_days", "Срок оплаты", 3650),
        ("acceptance_days", "Срок приёмки", 3650),
    ):
        if deal[field] in (None, ""):
            deal[field] = "" if draft else None
            continue
        if draft and isinstance(deal[field], str) and re.fullmatch(r"[0-9]{0,16}", deal[field]):
            continue
        if type(deal[field]) is not int or not 1 <= deal[field] <= maximum:
            abort(400, f"В поле «{label}» укажите целое число от 1 до {maximum}.")
    partial = not (data["template"] and data["policy"] and all(deal.values()))
    if "options" in data or (partial and not draft):
        opts = data.get("options", {})
        if not isinstance(opts, dict):
            abort(400, "Проверьте параметры проверки.")
        opts = _object({**DEFAULT_OPTIONS, **opts}, set(DEFAULT_OPTIONS))
        if (opts["side"] not in ("both", "customer", "provider")
                or opts["kind"] not in ("unknown", "services", "other")
                or any(type(opts[key]) is not bool for key in ("legal", "risks", "contradictions", "completeness"))):
            abort(400, "Проверьте параметры проверки.")
        if (not draft and not any((data["template"], data["policy"], *deal.values()))
                and not any(opts[k] for k in ("legal", "risks", "contradictions", "completeness"))):
            abort(400, "Выберите хотя бы одно направление проверки или добавьте источник для сравнения.")
        data["options"] = opts
    return data
