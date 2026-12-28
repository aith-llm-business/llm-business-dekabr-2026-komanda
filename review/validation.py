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


def _inputs(raw, *, draft=False) -> dict:
    data = _object(raw, {"title", "contract", "template", "policy", "deal"})
    for field, label in (("title", "Название"), ("contract", "Договор"),
                         ("template", "Шаблон"), ("policy", "Регламент")):
        limit = 180 if field == "title" else documents.MAX_CHARS
        value = _text(data[field], label, limit, required=not draft)
        if draft:
            # При возобновлении ввода сохраняем также отступы и пустые строки.
            continue
        if field != "title" and not any(char.isalpha() for char in value):
            abort(400, f"Для поля «{label}» нужен читаемый текст.")
        data[field] = value
    deal = _object(data["deal"], {"amount", "payment_days", "acceptance_days"})
    for field, label, maximum in (
        ("amount", "Стоимость услуг", 9_999_999_999_999),
        ("payment_days", "Срок оплаты", 3650),
        ("acceptance_days", "Срок приёмки", 3650),
    ):
        if draft and isinstance(deal[field], str) and re.fullmatch(r"[0-9]{0,16}", deal[field]):
            continue
        if type(deal[field]) is not int or not 1 <= deal[field] <= maximum:
            abort(400, f"В поле «{label}» укажите целое число от 1 до {maximum}.")
    return data
