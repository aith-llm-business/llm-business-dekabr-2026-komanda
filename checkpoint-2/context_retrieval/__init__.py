"""Поиск контекста по четырём материалам согласования договора."""

from __future__ import annotations

from collections import Counter
import json
from math import log
from pathlib import Path
import re
from typing import TypedDict


class Fragment(TypedDict):
    id: str
    doc_id: str
    source_kind: str
    title: str
    version: str
    section: str
    active: bool
    text: str


class RankedFragment(Fragment):
    score: float


class Context(TypedDict):
    query: str
    status: str
    reason: str
    fragments: list[RankedFragment]


SOURCE_KINDS = {"contract", "template", "regulation", "deal"}
TEXT_FIELDS = {"id", "doc_id", "title", "version", "section", "text"}
STOP_WORDS = set("""
а без бы был была были быть в во вот где да для до его ее если же за и из или их к как
какие каким какой какая какое какие кто ли между мне может могут надо на над нам наш не
него нет ни но о об обо от по под после при про с со то того тот тут уже у чем что чтобы это
этом что если есть еще только покажи покажите проверь проверьте найди найдите сравни сверить подскажите скажи
где указано указаны говорит сказано действует действующие актуальный действующей актуальной
договор договора договоре договору договором проект проекта проекте условие условия
условий договоры услуг услуга услуге услугу услуги пункт пункты положение положения
согласован согласованы согласовано согласованная согласованное согласованные действующее
""".split())
WORD = re.compile(r"[а-яa-z0-9]+")
ENDING = re.compile(
    r"(?:иями|ями|ами|ыми|ими|ого|ему|ому|ыми|иях|ями|ией|иям|ия|ий|ый|ой|ая|яя|ое|ее|ие|ые|"
    r"ам|ям|ях|ах|ов|ев|ей|ом|ем|ю|я|а|у|е|о|и|ы|ь)$"
)

# Унифицируем частые формулировки в запросах и документах, сохраняя исходные тексты.
CONCEPTS = {
    "payment": r"\b(?:опла[тч]\w*|плат[её]ж\w*|расч[её]т\w*|перечисл\w*|заплат\w*|уплат\w*|аванс\w*|предоплат\w*)",
    "acceptance": r"\b(?:при[её]м[кщ]\w*|принима\w*|принять|примет|работ\w* принят\w*|провер\w* результат\w*|"
                  r"провер\w* отч[её]т\w*|замечани\w* по результат\w*)",
    "price": r"\b(?:цен[аыеуой]\w*|стоимост\w*|сумм\w*|бюджет\w*|вознаграждени\w*|тариф\w*|расценк\w*)",
    "price_change": r"\b(?:односторон\w*|допсоглаш\w*|дополнительн\w* соглашен\w*|"
                    r"(?:измен\w*|пересмотр\w*|пересматр\w*|увелич\w*|поднят\w*|подня\w*|"
                    r"повыс\w*|повыш\w*|корректир\w*|меня\w*)\s+(?:(?:общ\w*|фиксированн\w*|стоимость)\s+)?"
                    r"(?:цен\w*|бюджет\w*|стоимост\w*|сумм\w*|тариф\w*|вознаграждени\w*|расценк\w*))",
    "act": r"\b(?:акт\b|акта\b|акту\b|актом\b|акте\b|акты\b|актов\b|двусторонн\w* документ\w*|"
           r"документ\w* о при[её]мке|документ\w* о приёме|подтвержда\w*[^.?]{0,28}работ\w* принята)\b",
    "confidentiality": r"\b(?:конфиденц\w*|неразглаш\w*|разглаш\w*|раскры\w*|тайн\w*|третьим лиц\w*|"
                       r"посторонн\w*|передав\w* материал\w*)",
}
PATTERNS = {concept: re.compile(pattern) for concept, pattern in CONCEPTS.items()}
SCOPE = {
    "contract": re.compile(r"\b(?:в|по|согласно|из)\s+(?:проект[еуа]?(?:\s+договор\w*)?|договор[еу]|черновик\w*)\b"),
    "template": re.compile(r"\b(?:шаблон\w*|типов\w* договор\w*|типов\w* форм\w*|типов\w* текст\w*)"),
    "regulation": re.compile(r"\b(?:регламент\w*|внутренн\w* правил\w*)"),
    "deal": re.compile(r"\b(?:карточк\w* сделк\w*|параметр\w* сделк\w*|по сделке|согласованн\w* услови\w* сделк\w*|согласованн\w* срок\w*|для (?:этой )?сделки)"),
}
LOCATOR = re.compile(r"\b(?:п(?:ункт)?\.?|раздел)\s*(\d+(?:\.\d+)*)\b")
SCOPE_WORDS = re.compile(r"\b(?:сравн\w*|сопостав\w*|свер\w*|отлич\w*|противореч\w*)")
VAGUE_TIMING = re.compile(r"\b(?:срок\w*|сколько дней|дедлайн\w*|врем[яени]+)\b")
VAGUE_REQUEST = {"проверк", "проверить", "согласован", "согласовать", "можн", "нужно", "посмотр",
                 "посмотри", "правил", "сделк", "сделке", "применим", "срок", "порядок", "сравн", "сравнить",
                 "как", "должн", "какой", "обязательн", "обязанност", "вс", "все", "расскаж",
                 "расскажи", "проверь", "покаж", "покажи", "провер", "подробн", "эт"}


def load_corpus(path: Path | str) -> list[Fragment]:
    """Прочитать UTF-8 JSON и проверить реквизиты источников."""
    with Path(path).open(encoding="utf-8") as file:
        data = json.load(file)
    fragments = data.get("fragments") if isinstance(data, dict) else None
    if not isinstance(fragments, list) or not fragments:
        raise ValueError("Корпус должен содержать непустой список fragments.")
    ids = set()
    for fragment in fragments:
        if not isinstance(fragment, dict):
            raise ValueError("Каждый фрагмент должен быть объектом.")
        invalid = [key for key in sorted(TEXT_FIELDS)
                   if not isinstance(fragment.get(key), str) or not fragment[key].strip()]
        if invalid:
            raise ValueError("Незаполненные реквизиты фрагмента — " + ", ".join(invalid))
        if fragment.get("source_kind") not in tuple(SOURCE_KINDS) or type(fragment.get("active")) is not bool:
            raise ValueError(f"Фрагмент {fragment['id']} должен иметь тип источника и признак active.")
        if fragment["id"] in ids:
            raise ValueError(f"Повтор идентификатора {fragment['id']}.")
        ids.add(fragment["id"])
    return fragments


def _normalized(text: str) -> str:
    return text.casefold().replace("ё", "е")


def _terms(text: str) -> set[str]:
    return {ENDING.sub("", token) if len(token) >= 5 else token
            for token in WORD.findall(_normalized(text))
            if len(token) > 1 and token not in STOP_WORDS and not token.isdigit()}


def _concepts(text: str, *, is_query: bool = False) -> set[str]:
    matched = {key for key, pattern in PATTERNS.items() if pattern.search(text)}
    if "price_change" in matched:
        matched.discard("price")
    # Акт приёмки обозначает самостоятельное условие. Оставляем второй замысел,
    # когда названы также сроки или порядок приёмки.
    if "act" in matched and "payment" in matched and not re.search(
        r"\b(?:оформ\w* акт\w*|акт\w* (?:обязательн\w*|подписыва\w*)|(?:и|или) акт\b)", text
    ):
        matched.discard("act")
    if "act" in matched and not re.search(r"\b(?:срок\w*|дн\w*|порядок)\s+приемк\w*", text):
        matched.discard("acceptance")
    if not is_query and "payment" in matched and re.search(r"\bпосле приемки\b", text):
        matched.discard("acceptance")
    return matched


def _scope(text: str) -> set[str]:
    selected = {kind for kind, pattern in SCOPE.items() if pattern.search(text)}
    if selected == {"deal"} and re.search(r"\bсогласованн\w* срок\w*|\bдля (?:этой )?сделки", text):
        return selected
    return selected if selected and (not SCOPE_WORDS.search(text) or len(selected) > 1) else SOURCE_KINDS


def _rank(
    candidates: list[Fragment], query_terms: set[str], query_concepts: set[str],
) -> list[RankedFragment]:
    indexed = [(item, _terms(item["text"]), _concepts(_normalized(item["text"]))) for item in candidates]
    df = Counter(term for _, terms, _ in indexed for term in terms)
    results = []
    for item, terms, concepts in indexed:
        shared = terms & query_terms
        # Общие слова о согласовании и условиях сами по себе не обосновывают выдачу.
        shared = shared - VAGUE_REQUEST
        same_concepts = concepts & query_concepts
        if not same_concepts and (query_concepts or not shared):
            continue
        overlap = sum(log(1 + len(indexed) / (1 + df[word])) for word in sorted(shared))
        score = 4 * len(same_concepts) + overlap
        results.append(RankedFragment(**{**item, "score": round(score, 6)}))
    return sorted(results, key=lambda row: (-row["score"], row["id"]))


def retrieve(query: str, fragments: list[Fragment], k: int = 5) -> Context:
    """Вернуть до k точных фрагментов, их реквизиты и статус сборки контекста."""
    if not isinstance(query, str) or len(query) > 2000:
        raise ValueError("Запрос должен быть строкой до 2 000 символов.")
    if type(k) is not int or not 1 <= k <= 50:
        raise ValueError("K должно быть целым числом от 1 до 50.")

    text = _normalized(query)
    concepts = _concepts(text, is_query=True)
    terms = _terms(text)
    sections = set(LOCATOR.findall(text))
    scope = _scope(text)
    candidates = [item for item in fragments if item["active"] and item["source_kind"] in scope]

    def empty(status: str, reason: str) -> Context:
        return {"query": query, "status": status, "reason": reason, "fragments": []}

    if sections:
        located = [item for item in candidates if item["section"] in sections]
        if len(scope) > 1 and len({item["doc_id"] for item in located}) > 1 and not concepts:
            return empty("clarification", "Уточните, из какого документа нужен пункт.")
        if not located:
            return empty("no_results", "Пункт с таким номером не найден в выбранных источниках.")
        # Явная ссылка на пункт имеет приоритет над его формулировкой.
        ranked = [RankedFragment(**{**item, "score": 1.0}) for item in sorted(located, key=lambda row: row["id"])]
    else:
        if not concepts and (VAGUE_TIMING.search(text) or not terms - VAGUE_REQUEST):
            return empty("clarification", "Уточните, какое условие договора нужно проверить.")
        ranked = _rank(candidates, terms, concepts)
        if not ranked:
            return empty("no_results", "В доступных источниках не найдено подходящих фрагментов.")
    return {"query": query, "status": "ok", "reason": "Найдены фрагменты для проверки.",
            "fragments": ranked[:k]}
