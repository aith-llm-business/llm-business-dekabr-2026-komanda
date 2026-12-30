"""Личная библиотека версий и декларативные ограничения для новых проверок."""
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import re

from flask import abort, jsonify, request

from . import accounts, classification, documents, engine, scope
from .retrieval import clauses
from .validation import _object, _text

LIMITS = {
    # Заголовок правила, единица, допустимый минимум и максимум настройки, поле проверки.
    "max_price": ("Максимальная стоимость", "₽", 1, 9_999_999_999_999, "amount"),
    "min_payment": ("Минимальный срок оплаты", "кал. дн.", 1, 3650, "payment"),
    "max_payment": ("Максимальный срок оплаты", "кал. дн.", 1, 3650, "payment"),
    "max_acceptance": ("Максимальный срок приёмки", "кал. дн.", 1, 3650, "acceptance"),
    "max_advance": ("Максимальный аванс", "%", 0, 100, "advance"),
}
TOPICS = {
    "confidentiality": ("Конфиденциальность", r"конфиденц|неразглашен|не раскрыва|не разглаша|коммерческ\w+ тайн"),
    "act": ("Акт приёмки", r"\bакт(?:а|ом|у|е|ы|ов)?\b.{0,30}(?:приемк|оказанн|выполненн)"),
    **scope.TOPICS,
}


def today():
    return date.today().isoformat()


def _effective(value, *, initial=False):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        abort(400, "Укажите дату начала действия.")
    try:
        date.fromisoformat(value)
    except ValueError:
        abort(400, "Проверьте дату начала действия.")
    if not initial and value < today():
        abort(400, "Для новой редакции выберите сегодняшнюю или будущую дату.")
    return value


def _check_revision(submitted, latest):
    if type(submitted) is not int or submitted < 0:
        abort(400, "Укажите номер редакции.")
    if submitted != latest:
        abort(409, "Уже есть новая редакция. Обновите страницу и сверьте изменения.")


def _status(revision, active, last):
    if revision == active:
        return "active"
    # Более новая действующая редакция отменяет отложенную публикацию предыдущей.
    return "planned" if revision > active and revision == last else "archived"


def _history(rows):
    versions = [dict(row) for row in rows]  # по убыванию номера
    now = today()
    active = next((v["revision"] for v in versions if v["effective"] <= now), 0)
    for v in versions:
        v["state"] = _status(v["revision"], active, versions[0]["revision"])
    return versions


def _material(title, text):
    title = _text(title, "Название", 180)
    text = _text(text, "Документ", documents.MAX_CHARS)
    if not title.isprintable() or not any(c.isalpha() for c in text):
        abort(400, "Укажите название в одну строку и добавьте читаемый текст документа.")
    return title, text


def _save_edition(db, item_id, number, effective, title, text, created_at):
    db.execute("""
        INSERT INTO library_versions(document_id, revision, effective, title, text, created_at)
        VALUES(?,?,?,?,?,?)
    """, (item_id, number, effective, title, text, created_at))


# Даты не сравниваются как номера. На запрошенную дату последняя уже вступившая
# в силу редакция замещает более ранние, в том числе выпущенные тем же днём.
def catalog(db, actor, *, all_documents=False):
    rows = db.execute("""
        WITH chosen AS (
            SELECT l.id, l.kind, l.rowid AS seq,
                MAX(v.revision) AS latest,
                MAX(CASE WHEN v.effective <= ? THEN v.revision END) AS active
            FROM library l JOIN library_versions v ON v.document_id=l.id
            WHERE l.owner_id=? GROUP BY l.id
        )
        SELECT c.id, c.kind, v.title, v.text, v.created_at, v.revision, v.effective,
            c.latest, future.effective AS scheduled, c.active
        FROM chosen c JOIN library_versions v ON v.document_id=c.id
            AND v.revision=COALESCE(c.active,c.latest)
        LEFT JOIN library_versions future ON future.document_id=c.id
            AND future.revision=c.latest AND c.latest > COALESCE(c.active,0)
        ORDER BY v.created_at DESC,c.seq DESC
    """, (today(),actor))
    if all_documents:
        return [dict(row) for row in rows]
    return [{key: row[key] for key in ("id","kind","title","text","created_at")}
            for row in rows if row["active"] is not None]


def _config(data):
    limits, required = data["limits"], data["required"]
    if not isinstance(limits, dict) or set(limits)-set(LIMITS) or type(data["enabled"]) is not bool:
        abort(400, "Проверьте числовые требования и режим применения.")
    for key, value in limits.items():
        title, unit, low, high, _ = LIMITS[key]
        if type(value) is not int or not low <= value <= high:
            abort(400, f"«{title}» должно быть целым числом от {low} до {high} {unit}")
    if limits.get("min_payment", 1) > limits.get("max_payment", 3650):
        abort(400, "Минимальный срок оплаты превышает максимальный.")
    if (not isinstance(required, list) or len(required)>len(TOPICS)
            or not all(isinstance(k, str) and k in TOPICS for k in required)
            or len(required)!=len(set(required))):
        abort(400, "Проверьте список обязательных тем.")
    if not limits and not required and data["enabled"]:
        abort(400, "Укажите хотя бы одно ограничение или обязательную тему.")
    return dict(enabled=data["enabled"],limits=limits,required=required)


def _policy(row):
    return {k:v for k,v in dict(row).items() if k != "config"} | json.loads(row["config"])


def _settings(db, actor):
    histories = _history(db.execute("""
        SELECT revision, effective, created_at, config FROM policy_versions
        WHERE owner_id=? ORDER BY revision DESC
    """, (actor,)))
    return dict(today=today(), versions=[_policy(row) for row in histories],
                topics=[dict(key=k,title=v[0]) for k,v in TOPICS.items()],
                limits=[dict(key=k,title=v[0],unit=v[1],low=v[2],high=v[3]) for k,v in LIMITS.items()])


def install(app, store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS policy_versions (
                owner_id TEXT NOT NULL REFERENCES users(id),
                revision INTEGER NOT NULL, effective TEXT NOT NULL,
                created_at TEXT NOT NULL, config TEXT NOT NULL,
                PRIMARY KEY(owner_id,revision))
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS library_versions (
                document_id TEXT NOT NULL REFERENCES library(id) ON DELETE CASCADE,
                revision INTEGER NOT NULL, effective TEXT NOT NULL,
                title TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL,
                PRIMARY KEY(document_id,revision))
        """)
        db.execute("""
            INSERT INTO library_versions(document_id, revision, effective, title, text, created_at)
            SELECT id, 1, date(created_at,'localtime'), title, text, created_at FROM library
            WHERE NOT EXISTS (SELECT 1 FROM library_versions v WHERE v.document_id=library.id)
        """)

    @app.get("/api/library/<item_id>/editions")
    def editions(item_id):
        with store.connect() as db:
            actor = accounts.require_user(db)["id"]
            items = _history(db.execute("""
                SELECT v.revision, v.effective, v.title, v.text, v.created_at
                FROM library_versions v JOIN library l ON l.id=v.document_id
                WHERE v.document_id=? AND l.owner_id=? ORDER BY v.revision DESC
            """, (item_id, actor)))
            if not items:
                abort(404)
            return jsonify(items)

    @app.post("/api/library/<item_id>/editions")
    def revise(item_id):
        data = _object(request.get_json(), {"revision", "title", "text", "effective"})
        title, text = _material(data["title"], data["text"])
        effective = _effective(data["effective"])
        with store.connect(write=True) as db:
            actor = accounts.require_user(db)["id"]
            original = db.execute("""
                SELECT v.revision, v.effective FROM library_versions v JOIN library l ON l.id=v.document_id
                WHERE l.owner_id=? AND l.id=? ORDER BY v.revision DESC LIMIT 1
            """, (actor,item_id)).fetchone()
            if not original:
                abort(404)
            _check_revision(data["revision"], original["revision"])
            _schedule(effective, original)
            _save_edition(db,item_id,data["revision"]+1,effective,title,text,datetime.now(timezone.utc).isoformat())
            accounts.record(db, actor, "Добавлена редакция документа в личную библиотеку")
            return jsonify(catalog(db,actor,all_documents=True)), 201

    @app.get("/api/policies")
    def read_rules():
        with store.connect() as db:
            return jsonify(_settings(db,accounts.require_user(db)["id"]))

    @app.post("/api/policies")
    def save_rules():
        data = _object(request.get_json(), {"revision", "effective", "enabled", "limits", "required"})
        effective = _effective(data["effective"])
        settings = _config(data)
        with store.connect(write=True) as db:
            actor = accounts.require_user(db)["id"]
            previous = db.execute("""
                SELECT revision, effective FROM policy_versions
                WHERE owner_id=? ORDER BY revision DESC LIMIT 1
            """,(actor,)).fetchone()
            _check_revision(data["revision"],previous["revision"] if previous else 0)
            _schedule(effective,previous)
            db.execute("""
                INSERT INTO policy_versions(owner_id, revision, effective, created_at, config)
                VALUES(?,?,?,?,?)
            """,(actor,data["revision"]+1,effective,datetime.now(timezone.utc).isoformat(),
                 json.dumps(settings,ensure_ascii=False)))
            accounts.record(db, actor, "Сохранена редакция правил компании")
            return jsonify(_settings(db,actor)), 201


def _schedule(effective,previous):
    if previous and today() < previous["effective"] < effective:
        abort(409,"Уже запланирована редакция. Для её замены укажите ту же или более раннюю дату.")

_ADVANCE = re.compile(r"\b(?:аванс\w*|предоплат\w*|предварительн\w* оплат\w*)\b")
_PERCENT = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:%|процент\w*)")
_NO_ADVANCE = re.compile(
    r"\b(?:без (?:аванса|предоплаты)|(?:аванс|предоплата) (?:отсутствует|"
    r"не (?:предусмотрен|вносит|выплач|перечисл|примен)))"
)


def _advance(part):
    values = _PERCENT.findall(part)
    if not values and _NO_ADVANCE.search(part):
        return Decimal(0)
    if len(values) != 1 or re.search(
        r"(?:от|не менее|свыше|минимум|не|более)\s+\d|\d\s*(?:[–—/-]|или|либо|до)\s*\d|"
        r"пени|штраф|неустойк|ндс|остаток|при условии|по выбору", part,
    ):
        return None
    value = Decimal(values[0].replace(",","."))
    return value if value <= 100 else None


def _reading(key, rows):
    readings = []
    for row in rows:
        if key == "advance":
            for part in engine._STATEMENTS.split(row.normalized):
                if _ADVANCE.search(part):
                    readings.append((row,_advance(part)))
        else:
            for part in engine._numeric_parts(key, row.normalized):
                value, error = engine._extract_number(key,part)
                readings.append((row,None if error else value))
    if not readings:
        return None, None
    if len({v for _,v in readings}) != 1:
        return readings[0][0], None
    return readings[0]


def check(data, settings):
    rows = clauses(data["contract"])
    source = f"Правила компании · редакция {settings['revision']}"
    checks = []
    findings = []
    for key, threshold in settings["limits"].items():
        title, unit, _, _, metric = LIMITS[key]
        row, actual = _reading(metric, rows)
        ref = f"{title} — {threshold:,} {unit}".replace(",", " ")
        code = f"rule_{key}"
        item = dict(code=code, title=title, scope="limit", requirement=ref,
                    location=row.location if row else "", quote=row.text if row else "")
        checks.append(item)
        if actual is None:
            findings.append(scope.finding(code,title,row,source,ref,
                "Не удалось подтвердить одно значение в нужных единицах.",
                "Проверьте условие и приложения вручную. Сверьте с требованием компании.", kind="clarify"))
        elif (actual < threshold if key.startswith("min_") else actual > threshold):
            result = format(actual,"f").replace(".",",")
            findings.append(scope.finding(code,title,row,source,ref,
                f"В договоре указано {result} {unit}. Это выходит за установленный предел.",
                "Согласуйте изменение условия или зафиксируйте основание для исключения.", kind="deviation"))
    for key in settings["required"]:
        title, pattern = TOPICS[key]
        match = re.compile(pattern).search
        row = next((r for r in rows if match(r.normalized)),None)
        code = f"rule_{key}"
        ref = f"Обязательное условие — {title.lower()}"
        checks.append(dict(code=code,title=f"{title} · обязательная тема",scope="topic",requirement=ref,
                           location=row.location if row else "", quote=row.text if row else ""))
        if row is None:
            findings.append(scope.finding(code,f"{title} · обязательная тема",None,source,ref,
                "Упоминание обязательного условия не найдено в тексте договора.",
                "Проверьте формулировку и приложения. Если условие отсутствует, согласуйте дополнение.",
                kind="missing"))
    return checks,findings


def _stale(db, actor, data, on_date):
    old = []
    for kind in ("template","policy"):
        matches = db.execute("""
            SELECT v.revision, (
                SELECT MAX(now.revision) FROM library_versions now
                WHERE now.document_id=l.id AND now.effective<=?
            ) AS active
            FROM library l JOIN library_versions v ON v.document_id=l.id
            WHERE l.owner_id=? AND l.kind=? AND v.text=?
        """,(on_date,actor,kind,data[kind])).fetchall()
        if matches and not any(r["revision"]==r["active"] for r in matches):
            old.append("шаблон" if kind=="template" else "регламент")
    return old


def apply(store, actor, report):
    """Зафиксировать редакцию при проверке. При чтении отчёта повторно не вычисляется."""
    on_date = today()
    with store.connect() as db:
        if accounts.require_user(db)["id"] != actor:
            abort(401)
        old = _stale(db, actor, report["inputs"], on_date)
        row = db.execute("""
            SELECT revision, effective, config FROM policy_versions
            WHERE owner_id=? AND effective<=? ORDER BY revision DESC LIMIT 1
        """,(actor,on_date)).fetchone()
    if old:
        report["warning"] = (report["warning"] +
            " Проверьте актуальность материалов. С недействующей редакцией в библиотеке совпадает " +
            " и ".join(old) + ".").strip()
    if not row:
        return
    settings = _policy(row)
    report["policy_version"] = {key:settings[key] for key in ("revision","enabled","effective")}
    if not settings["enabled"]:
        return
    report["policy_version"] = settings
    checks, findings = check(report["inputs"], settings)
    current = {item["code"]:item for item in report["findings"]}
    for item in findings:
        basic = item["code"].removeprefix("rule_")
        if basic in current and current[basic]["kind"] == item["kind"] == "missing":
            # Одно и то же отсутствие уже требует решения. Его источник не заменяем.
            next(check for check in checks if check["code"] == item["code"])["related"] = basic
            continue
        report["findings"].append(dict(item,status="pending",note="",edited_suggestion=""))
    report["findings"].sort(key=classification.priority)
    report["coverage"].extend(checks)
