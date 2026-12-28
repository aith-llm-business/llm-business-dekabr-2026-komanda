"""Представление для классификации. Ссылки и цитаты строятся по исходным строкам."""
import re

# Только явные номера абзацев с точкой или скобкой перед словами.
# Не удаляем даты, суммы, ссылки на другие пункты или числовое начало фразы.
_PREFIX = re.compile(r"^(?:п\.\s*)?\d{1,3}(?:\.\d{1,3})*[.)]\s+(?=[А-ЯЁA-Z])")
_REFERENCE = re.compile(r"(?<!^)\b(?:пп?\.|пункт\w*)\s*\d", re.IGNORECASE)


def classify_lines(lines):
    if any(_REFERENCE.search(line) for line in lines):
        return list(lines)
    result = [_PREFIX.sub("", line, count=1) for line in lines]
    if len(set(result)) < len(set(lines)):
        return list(lines)
    return result

