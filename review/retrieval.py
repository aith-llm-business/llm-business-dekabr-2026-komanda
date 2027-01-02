"""Локальный гибридный поиск по одному комплекту документов.

В индексе нет эталонов или предсказаний. Текст, возвращаемый для цитирования,
хранится отдельно от вспомогательных терминов и признаков ранжирования.
"""

from collections import Counter
from dataclasses import asdict, dataclass
from functools import cached_property
from math import log1p, sqrt
import re

from . import semantics


LABELS = {"contract": "Договор", "template": "Шаблон", "policy": "Регламент", "deal": "Параметры сделки"}
DEAL_FIELDS = {
    "amount": "Общая стоимость услуг, ₽",
    "payment_days": "Срок оплаты после подписания акта, в календарных днях",
    "acceptance_days": "Срок приёмки результата, в календарных днях",
}
QUERIES = {
    "amount": "Общая стоимость услуг в рублях",
    "payment": "Срок оплаты в календарных днях",
    "acceptance": "Срок приёмки результата в календарных днях",
    "price_change": "Одностороннее изменение цены по соглашению сторон",
    "act": "Оформление двустороннего акта оказанных услуг",
    "confidentiality": "Конфиденциальность и неразглашение сведений третьим лицам",
}


def _norm(value: str) -> str:
    return value.casefold().replace("ё", "е")


@dataclass(frozen=True)
class Clause:
    text: str
    location: str
    section: str = ""
    version: str = ""

    @cached_property
    def normalized(self) -> str:
        # Пробелы и переносы нормализуются только для поиска и правил.
        return " ".join(_norm(self.text).split())


# Только отдельный заголовок во внутренних материалах определяет статус блока.
# В договоре такие строки никогда не выключают проверку последующих условий.
_REVISION = re.compile(
    r"^(?:#{1,4}\s*)?\[?(?:(?:шаблон|регламент|приложение)\s*[·:—-]\s*)?"
    r"(?P<label>архив(?:ная|ный)?|устаревшая|утратившая силу|недействующая|"
    r"действующая|актуальная|текущая|действует|актуально)"
    r"(?:\s+(?:редакция|версия|документ|раздел))?(?:\s*(?:№|от|[·:—-])?\s*[\d./-]+)?\]?:?$"
)
_DOC_VERSION = re.compile(r"^(?:[^.!?;№\d]{0,80}[·—–-]\s*)?(?:редакция|версия)\s*(?:№|от)?\s*[\d./-]+$")
_NUMBERED = re.compile(r"^(?:п\.\s*)?(\d+(?:\.\d+)*)[.)]?\s+(.+)", re.DOTALL)
_LINE_BREAK = re.compile(r"\r?\n|(?<=[.!?;])(?<!\bп\.)\s+(?=\d+(?:\.\d+)+\.?\s+[А-ЯЁ])")
_SECTION = re.compile(
    r"(?:предмет|цен[аы]|стоимость|расчеты|порядок|права|ответственность|условия|"
    r"сроки?|конфиденциальность|приемка|оплата|сдача|заключительные|расторжение|"
    r"прочие|реквизиты|обязательства|раздел)\b"
)


def _windows(text: str, size: int = 720):
    """Длинная строка из PDF режется по предложениям, иначе по пробелам."""
    start = 0
    while len(text) - start > size:
        end = max((i + 1 for i in range(start + size // 3, start + size - 1)
                   if text[i] in ".!?;" and text[i + 1].isspace()), default=0)
        if not end:
            end = text.rfind(" ", start + size // 2, start + size)
            end = start + size if end < 0 else end
        if fragment := text[start:end].strip():
            yield fragment
        start = end
        while start < len(text) and text[start].isspace():
            start += 1
    if start < len(text):
        yield text[start:]


def _section_title(number: str, body: str) -> bool:
    return ("." not in number and len(body) < 70 and not re.search(r"[.!?;]$|\d", body)
            and not re.search(r"требу|составля|запре|обяза[нт]|допуска|подпис|вправе|исключ|разреш", _norm(body)))


def _unnumbered_title(line: str) -> bool:
    return (len(line) < 58 and not re.search(r"[\d.!?;]", line) and _SECTION.match(_norm(line)) is not None
            and (line.endswith(":") or line.isupper() or len(line.split()) <= 2))


def _continues(line: str, following: str) -> bool:
    """Граница пункта важнее переноса. Текст нового пункта к цитате не добавляем."""
    normalized = _norm(following)
    if (not following or _REVISION.fullmatch(normalized) or _DOC_VERSION.fullmatch(normalized)
            or _unnumbered_title(following)):
        return False
    if re.fullmatch(r"(?:п\.\s*)?\d+(?:\.\d+)+[.)]?", line):
        return not _NUMBERED.match(following)
    point = _NUMBERED.match(line)
    if not point or _section_title(*point.groups()):
        return False
    # Оговорка может начинаться с новой строки после точки.
    if line[-1] in ".!?;:":
        return bool(re.match(
            r"(?:исключени\w* составля|(?:запрет|ограничение) не |однако\b|при отсутствии\b)", normalized,
        ))
    if re.match(r"\d+(?:[ \u00a0]\d{3})*\s*(?:руб|₽|календарн|рабоч|банковск|дн|день)", following):
        return True
    if _NUMBERED.match(following):
        return False
    return (following[0].islower() or bool(re.match(r"(?:Заказчик(?:а|у|ом)|Исполнител(?:я|ю|ем)|№\s*\d+)\b", following))
            or line.endswith("№") and following[0].isdigit())


def _paragraphs(document: str):
    """Сохраняем исходную подстроку при переносе незаконченного пункта в PDF."""
    start = 0
    for boundary in _LINE_BREAK.finditer(document):
        line = document[start:boundary.start()].strip()
        if line and len(line) < 720 and "\n" in boundary[0]:
            following = document[boundary.end():boundary.end() + 120].split("\n", 1)[0].strip()
            if _continues(line, following):
                continue
        if line:
            yield line
        start = boundary.end()
    if tail := document[start:].strip():
        yield tail


def clauses(document: str, source: str = "contract") -> list[Clause]:
    """Читаем активные пункты в исходном порядке без исправления цитат."""
    rows = []
    section = version = ""
    active = True
    for line in _paragraphs(document):
        if re.fullmatch(r"── Вложение \d+(?: · скан)? ──", line):
            section = version = ""
            active = True
            continue
        if source in {"template", "policy"}:
            match = _REVISION.fullmatch(_norm(line))
            if match:
                active = match["label"] in {"действующая", "актуальная", "текущая", "действует", "актуально"}
                section, version = "", line
                continue
            if not active:
                continue
            if _DOC_VERSION.fullmatch(_norm(line)):
                section, version = "", line
                continue
        match = _NUMBERED.match(line)
        if match:
            number, body = match.groups()
            if _section_title(number, body):
                section = f"Раздел {number}. {body}"
                continue
            location = f"п. {number}"
        else:
            if _unnumbered_title(line):
                section = line.rstrip(":")
                continue
            location = section or f"Строка {len(rows) + 1}"
        rows.extend(Clause(text, location, section, version) for text in _windows(line))
    return rows


@dataclass(frozen=True)
class Hit:
    source: str
    location: str
    text: str
    score: float
    version: str = ""


_STOP = set("""
в на во по и к от из за для до при не а ни но со у как что какой где нужен с о об под или
найди есть какой какие как договора договоре договор проект проекта проекте услуги услуг
шаблоне регламенте сделки шаблон регламент сделке карточке согласно наименование
""".split())
_ENDING = re.compile(r"(?:иями|ями|ами|ыми|ими|ого|ему|ому|иях|ией|иям|ия|ии|ию|ий|ый|ой|ая|яя|ое|ее|ие|ые|ам|ям|ях|ах|ов|ев|ей|ом|ем|ю|я|а|у|е|о|и|ы|ь)$")


def _terms(text: str) -> Counter:
    return Counter(_ENDING.sub("", token) if len(token) >= 5 else token
                   for token in re.findall(r"[а-яa-z0-9]+", text) if token not in _STOP and len(token) >= 2)


# Вектор со смысловыми осями для шести проверок. Вспомогательные признаки
# уточняют смысл совпадения, но сами по себе не подтверждают условие.
_PATTERNS = {
    "amount": r"\b(?:стоимост|цен[аыуюое]|сумм|бюджет|итого|гонорар|вознагражден|тариф|расценк|обойдется|уплачива|платит|уплатит)",
    "payment": r"\b(?:опла[тч]|предоплат|плат[еиё]|расчет|перечисл|уплат|заплат|аванс|денежн\w* перевод|погаш\w*.{0,30}(?:долг|задолжен)|"
               r"(?:деньги|средств|вознагражден).{0,60}(?:зачисл|поступ|перевод)|(?:поступ|зачисл|перев[ео]д).{0,45}(?:счет|средств|деньги))",
    "acceptance": r"\b(?:приемк|принима|принять|приняти|провер\w*.{0,35}(?:результат|работ|отчет)|"
                  r"(?:утвержден|рассмотрен|одобрен)\w*.{0,45}(?:результат|отчет)|замечан|возражен|мотивированн\w* отказ)",
    "price_change": r"\b(?:измен|меня|корректир|единоличн|односторон|индексир|пересм|повы[шс]|сни[жз]|увелич|фиксирован|подня|пересчит|неизмен|допсоглашен)",
    "act": r"\b(?:акт(?:а|ом|у|е|ы|ов)?\b|двусторонн\w* документ|документ\w* о (?:приемке|приеме))",
    "confidentiality": r"\b(?:конфиденц|неразглаш|разглаш|раскры|тайн|третьи[мх] лиц|посторонн|публиков|огласк|секрет|не сообща|не переда)",
    "days": r"\b(?:календарн|дн[яеих]|день|суток|рабоч\w* дн|месяц|недел|банковск\w* дн)",
    "rubles": r"\b(?:руб|rur\b|rub\b)|₽",
    "agreement": r"\b(?:соглаш|согласи|подпис|одобр|утвержд|запрет|запрещ|обязан|требу)",
}
_CONCEPTS = {key: re.compile(value) for key, value in _PATTERNS.items()}


def _vector(text: str) -> dict[str, float]:
    found = {key for key, pattern in _CONCEPTS.items() if pattern.search(text)}
    if "acceptance" in found and re.search(
        r"документ\w*.{0,32}(?:подтвержд|оформл|фиксир)|"
        r"чем (?:оформл|подтвержд)|подтвержд\w*.{0,22}документ", text
    ):
        found.add("act")
    if "price_change" in found and "amount" in found and "rubles" not in found:
        found.discard("amount")
    if "payment" in found and "days" in found and "rubles" not in found and not re.search(
        r"\b(?:стоимост|цен[аыуеой]|бюджет)", text
    ):
        found.discard("amount")
    if "act" in found and "payment" in found and not re.search(r"оформля|стороны подписывают|обязан\w* подписать", text):
        found.discard("act")
    if "acceptance" in found and ("act" in found or "payment" in found) and not re.search(
        r"срок\w*.{0,24}\b(?:проверки|приемки)|на приемку|приемк\w*.{0,40}дн", text
    ):
        found.discard("acceptance")
    if "acceptance" in found and re.search(r"основани\w* замечани|замечани\w* (?:к|по) договор", text):
        found.discard("acceptance")
    return {key: 1.0 if key in QUERIES else 0.45 for key in found}


def _cosine(left: dict, right: dict) -> float:
    if not left or not right:
        return 0.0
    dot = sum(weight * right.get(key, 0) for key, weight in sorted(left.items()))
    return dot / sqrt(sum(v*v for v in sorted(left.values())) * sum(v*v for v in sorted(right.values())))


_SCOPE = {
    "contract": re.compile(r"\b(?:в договор[еа]|в проекте|в черновике)"),
    "template": re.compile(r"\b(?:шаблон|типов\w* договор|типов\w* форм)"),
    "policy": re.compile(r"\b(?:регламент|внутренн\w* правил)"),
    "deal": re.compile(r"\b(?:параметр\w* сделк|карточк\w* сделк|по сделке)"),
}
_REFERENCE = re.compile(r"\b(?:п(?:ункт)?\.?|раздел)\s*(\d+(?:\.\d+)*)\b")


def _scope(query, source):
    return {source} if source else {s for s, pattern in _SCOPE.items() if pattern.search(query)}


def _passage(source, row):
    """Метки и заголовки помогают поиску, но никогда не попадают в цитату."""
    if source == "deal":
        return f"{row.location} {row.text}"
    paragraph = _NUMBERED.match(row.text)
    body = paragraph[2] if paragraph else row.text
    return f"{row.section[:70]} {body}".strip()


class Retriever:
    """Общий локальный индекс четырёх источников на время одной проверки."""

    def __init__(self, data: dict, *, index=True):
        self.neural_used = False
        self.rows = {key: clauses(data.get(key) or "", key) for key in ("contract", "template", "policy")}
        deal = data.get("deal") or {}
        self.rows["deal"] = [Clause(str(deal[key]), title)
                             for key, title in DEAL_FIELDS.items() if deal.get(key) not in (None, "")]
        if index:
            self._build_index()

    def _build_index(self):
        self.docs = []
        self.df = Counter()
        for source, rows in self.rows.items():
            for row in rows:
                text = row.normalized if source != "deal" else _norm(row.location) + " " + row.text
                words = _terms(text)
                self.df.update(words.keys())
                vector = _vector(text)
                if row.section:
                    # Привлекаем заголовок, только если тема пункта выражена
                    # косвенно. Числа и модальности берём из самого пункта.
                    axes = _vector(_norm(row.section))
                    if "amount" in axes and "rubles" in vector:
                        vector.setdefault("amount", .7)
                    if "days" in vector and not set(vector).intersection(QUERIES):
                        for axis in ("acceptance", "payment"):
                            if axis in axes:
                                vector[axis] = .7
                self.docs.append((source, row, words, vector, sum(words.values())))
        self.avg_length = sum(row[4] for row in self.docs) / max(len(self.docs), 1) or 1.0

    def prioritized(self, code: str, source: str) -> list[Clause]:
        """Сначала сильные совпадения. Остальные проверяем на противоречия и пропуски."""
        hits = self.search(QUERIES[code], 8, source)
        priority = {(hit.location, hit.text): idx for idx, hit in enumerate(hits)}
        return sorted(self.rows[source], key=lambda row: priority.get((row.location, row.text), len(hits)))

    def search(self, query: str, limit: int = 6, source: str | None = None) -> list[Hit]:
        if not hasattr(self, "docs"):
            self._build_index()
        if not isinstance(query, str) or len(query) > 2000:
            raise ValueError("Запрос должен быть строкой до 2 000 символов.")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Лимит должен быть от 1 до 100 фрагментов.")
        if source is not None and source not in LABELS:
            raise ValueError("Неизвестный источник.")
        query = _norm(query)
        scope = _scope(query, source)
        section = _REFERENCE.search(query)
        concepts = _vector(query)
        targets = set(concepts) & QUERIES.keys()
        terms = _terms(query)
        total = len(self.docs)
        lexical, semantic, features = {}, {}, {}
        for idx, (kind, row, words, vector, length) in enumerate(self.docs):
            if scope and kind not in scope:
                continue
            if section:
                number = re.escape(section[1])
                pattern = r"(?:п\. |Раздел )" + number + r"(?=\s|$|\.(?:\D|$))"
                locations = (row.location, row.section) if section[0].startswith("раздел") else (row.location,)
                if not any(re.match(pattern, location) for location in locations):
                    continue
                features[idx] = 1.0
                continue
            if targets and not targets.intersection(vector):
                continue
            bm25 = 0.0
            for term in terms:
                count = words.get(term, 0)
                if count:
                    idf = log1p((total - self.df[term] + .5) / (self.df[term] + .5))
                    bm25 += idf * count * 2.2 / (count + 1.2 * (.25 + .75 * length / self.avg_length))
            if bm25:
                lexical[idx] = bm25
            if targets:
                semantic[idx] = _cosine(concepts, vector)
                bonus = 0.0
                if "amount" in targets and "rubles" in vector:
                    bonus += .15
                if targets.intersection({"payment", "acceptance"}) and "days" in vector:
                    bonus += .12
                if "price_change" in targets and re.search(r"цен[аыуеой]|стоимост|тариф|вознагражден", row.normalized):
                    bonus += .18
                if "act" in targets:
                    if re.search(r"услуг|приемк|работ", row.normalized):
                        bonus += .13
                    if re.search(r"инвентаризац|сверк[аиу]|неисправност|имуществ|передач\w* (?:ключ|пропуск)", row.normalized):
                        bonus -= .25
                features[idx] = bonus

        # Взвешенная сумма обратных рангов. При равных весах сохраняем порядок
        # документа. Переранжирование учитывает тематические признаки пункта.
        scores = Counter()
        for channel in (lexical, semantic):
            for rank, idx in enumerate(sorted(channel, key=channel.get, reverse=True), start=1):
                scores[idx] += 3 / (7 + rank)
        scores.update(features)
        ordered = sorted(scores, key=lambda idx: (-scores[idx], idx))
        result = []
        for idx in ordered:
            if scores[idx] <= 0:
                continue
            kind, row, *_ = self.docs[idx]
            result.append(Hit(kind, row.location, row.text, round(scores[idx], 6), row.version))
            if len(result) == limit:
                break
        return result

    def search_neural(self, query: str, limit: int = 6, source: str | None = None) -> list[Hit]:
        """Для содержательных вопросов. Ссылка на пункт остаётся точным фильтром."""
        return self.search_many([query], limit, source)[0]

    def search_many(self, queries: list[str], limit: int = 6, source: str | None = None) -> list[list[Hit]]:
        """Один запуск MiniLM для нескольких условий одного комплекта, без общего кеша."""
        if not 1 <= len(queries) <= semantics.MAX_QUERIES:
            raise ValueError(f"Допустимо от 1 до {semantics.MAX_QUERIES} запросов.")
        self.neural_used = False
        results = [self.search(q, limit, source) for q in queries]
        active = [i for i, q in enumerate(queries) if q.strip() and len(q) <= semantics.MAX_CHARS
                  and not _REFERENCE.search(_norm(q))]
        if not active or not semantics.available():
            return results

        scopes = {i: _scope(_norm(queries[i]), source) or set(LABELS) for i in active}
        sources = set.union(*scopes.values())
        candidates = {(kind, row): _passage(kind, row) for kind, row, *_ in self.docs if kind in sources}
        # У очень длинных комплектов сохраняем первые совпадения каждого условия,
        # остальное место отдаём фрагментам по всей длине, включая конец документа.
        anchors = {(hit.source, hit.location, hit.text) for i in active for hit in results[i][:6]}
        selected = dict.fromkeys(text for (kind, row), text in candidates.items()
                                 if (kind, row.location, row.text) in anchors)
        remaining = list(dict.fromkeys(text for text in candidates.values() if text not in selected))
        room = semantics.MAX_PASSAGES - len(selected)
        if room <= 1:
            remaining = remaining[:max(0, room)]
        elif len(remaining) > room:
            remaining = [remaining[round(i * (len(remaining) - 1) / (room - 1))] for i in range(room)]
        passages = [*selected, *remaining][:semantics.MAX_PASSAGES]
        if not passages:
            return results
        matrix = semantics.similarities([queries[i] for i in active], passages)
        if matrix is None:
            return results
        self.neural_used = True
        for i, similarities in zip(active, matrix):
            scores = dict(zip(passages, similarities))
            ranked = {(hit.source, hit.location, hit.text): hit for hit in results[i]}
            for (kind, row), text in candidates.items():
                score = scores.get(text, -1)
                if kind not in scopes[i] or score < .35:
                    continue
                identity = (kind, row.location, row.text)
                old = ranked.get(identity)
                combined = score + .32 * (old.score if old else 0.0)
                ranked[identity] = Hit(kind, row.location, row.text, round(combined, 6), row.version)
            results[i] = sorted(ranked.values(), key=lambda hit: -hit.score)[:limit]
        return results


def evidence(data: dict, per_source: int = 2) -> dict:
    """Короткая трассировка поиска. Совпадение ещё не является основанием."""
    retrieval = Retriever(data)
    return {
        code: [asdict(hit) for key in LABELS for hit in retrieval.search(query, per_source, key)]
        for code, query in QUERIES.items()
    }


def select_lines(data: dict, max_chars: int = 5200) -> list[str]:
    """Сбалансированный контекст для модели. На выходе только строки договора."""
    if type(max_chars) is not int or max_chars < 1:
        raise ValueError("Бюджет контекста должен быть положительным целым числом.")
    retrieval = Retriever(data)
    rows = retrieval.rows["contract"]
    if sum(len(row.text) + 1 for row in rows) <= max_chars + 1:
        return [row.text for row in rows]
    indices = {}
    for idx, row in enumerate(rows):
        indices.setdefault((row.location, row.text), idx)
    # Для фиксированных шести тем порядок не должен зависеть от занятости
    # или тайм-аута MiniLM. Свободные вопросы используют search_many.
    rankings = [retrieval.search(query, 12, "contract") for query in QUERIES.values()]
    selected = set()
    remaining = max_chars + 1

    def add(idx):
        nonlocal remaining
        if idx in selected or not 0 <= idx < len(rows):
            return
        cost = len(rows[idx].text) + 1
        if cost <= remaining:
            selected.add(idx)
            remaining -= cost

    for rank in range(12):
        for hits in rankings:
            if rank < len(hits):
                item = hits[rank]
                add(indices[item.location, item.text])
    for idx in sorted(selected):
        add(idx - 1)
        add(idx + 1)
    if not selected:
        # Используем непосредственно текст, когда словарь не находит термина.
        for idx in range(len(rows)):
            add(idx)
    return [rows[idx].text for idx in sorted(selected)]
