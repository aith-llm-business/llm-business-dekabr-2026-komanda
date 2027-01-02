"""Локальная подборка норм. Обновляется только по команде администратора."""
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import json
import re
from threading import Lock

from flask import abort, current_app, g, has_app_context, jsonify, request

from . import updates
from .retrieval import clauses
from .validation import _object

_BASE = json.loads(Path(__file__).with_name("legal_data.json").read_bytes())
TITLES = {"law_" + k: v["title"] for k, v in _BASE["records"].items()}
_MAX = 96 * 1024
_ASSET = "Sverka-Law-RU.json"
# Поиск кандидатов по признакам. Условия применимости проверяются отдельно.
_PATTERNS = {key: re.compile(pattern) for key, pattern in {
    "limitation": r"исков\w* давност\w*.{0,85}(?:сокращ|увелич|изменя|устанавл|составля|согласован|равен|равн)|(?:сократ|изменить|установить).{0,55}исков\w* давност",
    "intent": r"(?:не несет|освобожд|исключа|огранич\w* ответствен|ответственност\w*.{0,15}огранич).{0,120}умышлен|умышлен\w*.{0,75}(?:не несет|освобожд|исключа|огранич)",
    "cancel": r"заказчик\w*.{0,50}(?:не вправе|не может|запрещ|не имеет права|не допускается).{0,65}(?:отказ|расторг)|(?:отказ|расторжение).{0,50}заказчик\w*.{0,50}(?:не допускается|запрещен)",
    "provider": r"исполнител\w*.{0,75}(?:отказ|расторг).{0,80}(?:без возмещения|не возмещая|не обязан возмещать)",
    "perform": r"(?:привлека|привлеч|переда|поручи)\w*.{0,55}(?:третьи|соисполнител|субподрядчик)",
    "consumer": r"(?:только|исключительно|единственн\w*).{0,55}(?:по месту|в суд|судом|подсудн)",
    "privacy": r"поруча\w*.{0,95}обработ\w*.{0,50}персональн\w* данн|поручени\w*.{0,60}обработ\w*.{0,32}персональн\w* данн",
    "secret": r"(?:вся|все|любые|любая).{0,80}коммерческ\w* тайн|коммерческ\w* тайн\w*.{0,60}(?:вся|все|любые|любая)\b",
    "sign": r"прост\w* электронн\w* подпис",
    "labour": r"(?:подчиня|соблюда|руководствова)\w*.{0,65}(?:трудов\w* распоряд|внутренн\w* трудов)|по штатному расписанию",
    "state": r"(?<!\d)44[\s‐‑–-]*фз\b",
    "procurement": r"(?<!\d)223[\s‐‑–-]*фз\b",
    "vat": r"ндс.{0,70}не выделя|не выделя\w*.{0,70}ндс",
}.items()}
assert _PATTERNS.keys() == _BASE["records"].keys()


def _validated(raw):
    if len(raw) > _MAX:
        raise ValueError
    doc = json.loads(raw)
    if doc.keys() != _BASE.keys() or doc["records"].keys() != _PATTERNS.keys():
        raise ValueError
    edition = date.fromisoformat(doc["edition"])
    if edition > date.today() or doc["edition"] != edition.isoformat():
        raise ValueError
    for key, entry in doc["records"].items():
        fixed = _BASE["records"][key]
        if (entry.keys() != fixed.keys() or entry["url"] != fixed["url"] or entry["ref"] != fixed["ref"]
                or any(not isinstance(s, str) or not s.strip() or len(s) > 700 or not s.isprintable()
                       for s in entry.values())
                or datetime.strptime(entry["version"], "%d.%m.%Y").date() > edition):
            raise ValueError
    return doc


def _catalog():
    return current_app.extensions["legal_catalog"] if has_app_context() and "legal_catalog" in current_app.extensions else _BASE


def _remote():
    # Только фиксированный объект в стабильном выпуске. Нет пользовательских URL и регулярных выражений.
    with updates._open(updates.LATEST) as response:
        meta = response.read(updates.MAX_INFO + 1)
    if len(meta) > updates.MAX_INFO:
        raise ValueError
    data = json.loads(meta)
    version = updates.describe(data)["latest"]
    assets = [x for x in data["assets"] if x.get("name") == _ASSET]
    if len(assets) != 1 or assets[0]["state"] != "uploaded" or not 1 <= assets[0]["size"] <= _MAX:
        raise ValueError
    with updates._open(f"{updates.RELEASES}/download/v{version}/{_ASSET}") as response:
        raw = response.read(_MAX + 1)
    if len(raw) != assets[0]["size"] or "sha256:"+sha256(raw).hexdigest() != assets[0]["digest"]:
        raise ValueError
    return _validated(raw)


def install(app, path):
    catalog = Path(path).with_suffix(".laws.json")
    app.extensions["legal_catalog"] = _BASE
    errors = (*updates._NETWORK_ERRORS, KeyError, TypeError, AttributeError)
    try:
        if catalog.is_file() and catalog.stat().st_size <= _MAX:
            saved = _validated(catalog.read_bytes())
            if saved["edition"] > _BASE["edition"]:
                app.extensions["legal_catalog"] = saved
    except errors:
        pass
    busy = Lock()

    @app.get("/api/legal")
    def version():
        return jsonify(edition=_catalog()["edition"], admin=g.user["role"] == "admin", size=len(_PATTERNS))

    @app.post("/api/legal/update")
    def refresh():
        _object(request.get_json(), set())
        if g.user["role"] != "admin":
            abort(403)
        if not busy.acquire(blocking=False):
            abort(409, "Уже проверяем обновления.")
        try:
            new = _remote()
            changed = new["edition"] > _catalog()["edition"]
            if changed:
                import tempfile
                with tempfile.NamedTemporaryFile(dir=catalog.parent, delete=False) as f:
                    temp = Path(f.name)
                    f.write(json.dumps(new, ensure_ascii=False).encode())
                try:
                    temp.replace(catalog)
                finally:
                    temp.unlink(missing_ok=True)
                app.extensions["legal_catalog"] = new
            return jsonify(edition=_catalog()["edition"], changed=changed)
        except errors:
            abort(502, "Не удалось проверить пакет правовых подсказок. Действующая подборка сохранена.")
        finally:
            busy.release()


def _applicable(data):
    text = " ".join(data["contract"].casefold().replace("ё", "е").split())
    kind = data["options"]["kind"]
    services = kind == "services" or (kind == "unknown" and bool(re.search(
        r"договор\w* (?:возмездн\w* )?оказания (?:\w+ ){0,3}услуг|возмездн\w* оказани\w* услуг", text[:3600])))
    if re.search(r"безвозмездн|без взимания платы|на бесплатной основе", text):
        services = False
    enabled = set(_PATTERNS)
    if not services:
        enabled -= {"cancel", "provider", "perform"}
    if not re.search(r"(?:исполнител\w*.{0,85}лично|личн\w* (?:оказани|исполнени))", text):
        enabled.discard("perform")
    if not re.search(r"потребител[ьяюеям]|личн\w* (?:нужд|цел)", text):
        enabled.discard("consumer")
    if re.search("перечень (?:обрабатываемых )?персональных данных", text) and "перечень действий" in text and "цел" in text:
        enabled.discard("privacy")
    if "перечень сведений" in text or "перечень информации" in text:
        enabled.discard("secret")
    if re.search(r"определени\w* лица|идентификаци\w* подпис|подписант\w* определя", text):
        enabled.discard("sign")
    if re.search(r"ответственност|неустойк|\bпен[ия]\b", text):
        enabled.discard("state")
    if "положение о закупке" in data["policy"].lower():
        enabled.discard("procurement")
    if not re.search(r"первичн\w* документ|расчетн\w* документ|счет\w*[- ]фактур", text):
        enabled.discard("vat")
    return enabled, services


def inspect(data):
    """Один наиболее ранний фрагмент на правило. В отчёт копируется использованная редакция."""
    catalog = _catalog()
    enabled, services = _applicable(data)
    hits = {}
    for row in clauses(data["contract"]):
        line = row.normalized
        for key, pattern in _PATTERNS.items():
            if key not in enabled or key in hits or not pattern.search(line):
                continue
            if key == "limitation" and re.search(r"не (?:изм|сокращ|увелич)|установлен\w* законом|в соответствии с|по закону", line):
                continue
            if key == "perform" and re.search(r"(?:не вправе|запрещ|не может).{0,32}привле", line):
                continue
            if key == "intent" and re.search(r"кроме|за исключением|не распространяется|не ограничива", line):
                continue
            entry = catalog["records"][key]
            # На длинном абзаце берём точный непрерывный фрагмент около сигнала.
            quote = row.text
            if len(quote) > 620:
                match = pattern.search(quote.lower().replace("ё", "е"))
                offset = max(0, match.start()-150) if match else 0
                quote = quote[offset:offset+620]
            hits[key] = dict(code="law_"+key, title=entry["title"], location=row.location, quote=quote,
                             source=entry["ref"], source_quote=entry["quote"], law_url=entry["url"],
                             law_version=entry["version"], reason=entry["reason"], suggestion=entry["action"],
                             kind="clarify", severity="clarify", risk="high" if key in
                             {"limitation", "intent", "cancel", "provider", "consumer", "labour"} else "medium")
    return list(hits.values()), dict(edition=catalog["edition"], services=services, size=len(_PATTERNS))


def scope_lines(report):
    data = report["inputs"]
    opts = data["options"]
    side = {"customer": "заказчик", "provider": "исполнитель", "both": "обе стороны"}[opts["side"]]
    docs = [title for field, title in (("contract","договор"), ("template","шаблон"),
            ("policy","регламент")) if data[field]]
    docs += [title for key, title in (("amount","сумма"), ("payment_days","срок оплаты"),
             ("acceptance_days","срок приёмки")) if data["deal"].get(key) is not None]
    checks = [name for key, name in (("risks", "риски"), ("completeness","полнота"),
              ("contradictions","противоречия"), ("legal","правовые риски РФ")) if opts[key]]
    yield "Материалы", ", ".join(docs).capitalize()+"."+(" Сравнение ограничено указанными источниками." if len(docs)<6 else "")
    yield "Сторона и направления", side.capitalize()+" · "+(", ".join(checks) or "сравнение с источниками")
    if law := report.get("law"):
        service = "Проверены признаки рисков по возмездным услугам." if law["services"] else "Правила для возмездных услуг не применялись."
        yield "Правовые ориентиры РФ", ("Подборка от "+law["edition"]+". "+service+
            " Охвачены отдельные формулировки. Проверьте применимость норм и редакцию на дату сделки.")
