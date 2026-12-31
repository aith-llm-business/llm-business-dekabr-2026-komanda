"""База согласованных решений. Записи дают контекст сотруднику и не меняют выводы правил."""
from datetime import date, datetime, timezone
import re
from uuid import uuid4

from flask import abort, jsonify, request

from . import accounts, scope
from .validation import _object, _text


TOPICS = dict(scope.CORE, **{key: item[0] for key, item in scope.TOPICS.items()})
KINDS = {"exception": "Исключение", "practice": "Рекомендация"}
REVIEWERS = {"admin", "approver"}
ACTIONS = {
    "approve": ("approved", "Одобрена запись"),
    "reject": ("rejected", "Отклонена запись"),
    "withdraw": ("withdrawn", "Снята с рассмотрения запись"),
    "revoke": ("revoked", "Отозвана запись"),
}
# Отдельные лимиты компании могут касаться той же темы.
LIMIT_TOPICS = {
    "max_price": "amount", "max_payment": "payment", "min_payment": "payment",
    "max_acceptance": "acceptance", "max_advance": "payment",
}


def today():
    return date.today().isoformat()


def counterparty(value):
    """Точное совпадение внутреннего кода. Не угадываем контрагента по тексту."""
    code = _text(value, "Код контрагента", 48, required=False)
    if code and not re.fullmatch(
        r"(?:[a-zA-Z0-9][a-zA-Z0-9_-]*|[а-яА-ЯёЁ0-9][а-яА-ЯёЁ0-9_-]*)", code,
    ):
        abort(400, "Для кода используйте цифры, буквы одного алфавита, дефис или подчёркивание. "
                   "Начните с буквы или цифры.")
    return code.upper()


def _day(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    abort(400, "Проверьте даты действия записи.")


def _line(value, label, limit):
    value = _text(value, label, limit)
    if not value.isprintable():
        abort(400, f"В поле «{label}» укажите текст в одну строку без управляющих символов.")
    return value


def _proposal(data, day):
    _object(data, {"counterparty", "topic", "kind", "term", "basis", "source", "valid_from", "valid_until"})
    code = counterparty(data["counterparty"])
    if not code:
        abort(400, "Укажите внутренний код контрагента.")
    for key, options in (("topic", TOPICS), ("kind", KINDS)):
        if not isinstance(data[key], str) or data[key] not in options:
            abort(400, "Выберите вид записи и тему из списка.")
    start, end = _day(data["valid_from"]), _day(data["valid_until"])
    if start < day or end < start:
        abort(400, "Начало действия должно быть не раньше сегодняшнего дня и не позже окончания.")
    return dict(counterparty=code, kind=data["kind"], topic=data["topic"],
                term=_text(data["term"], "Условие", 1200),
                basis=_text(data["basis"], "Обоснование", 800),
                source=_line(data["source"], "Источник", 240),
                valid_from=start, valid_until=end)


def _state(row, day):
    if row["state"] not in ("pending", "approved"):
        return row["state"]
    if row["valid_until"] < day:
        return "expired"
    if row["state"] == "pending":
        return "pending"
    return "planned" if row["valid_from"] > day else "active"


def _actions(row, user, day):
    state = _state(row, day)
    if state == "pending":
        if user["id"] == row["author_id"]:
            return ["withdraw"]
        if user["role"] in REVIEWERS:
            return ["approve", "reject"]
    if state in ("active", "planned") and user["role"] in REVIEWERS:
        return ["revoke"]
    return []


def _user(db):
    user = accounts.require_user(db)
    if request.headers.get("X-Sverka-User", user["id"]) != user["id"]:
        abort(401, "Учётная запись изменилась в другой вкладке.")
    return user


# Самостоятельная регистрация сотрудника не открывает чужие предложения.
# При явной выдаче доступа видны только одобренные и действующие решения.
_VISIBLE = """
    (:reviewer OR e.author_id=:actor OR (
        e.state='approved' AND :day BETWEEN e.valid_from AND e.valid_until
        AND EXISTS(SELECT 1 FROM knowledge_readers r WHERE r.entry_id=e.id AND r.reader_id=:actor)
    ))
"""


def _args(user, day):
    return {"actor": user["id"], "reviewer": user["role"] in REVIEWERS, "day": day}


def _entry(db, entry_id, revision, user, day):
    row = db.execute(f"SELECT e.* FROM knowledge_entries e WHERE e.id=:id AND {_VISIBLE}",
                     {**_args(user, day), "id": entry_id}).fetchone()
    if not row:
        abort(404, "Запись не найдена или доступ к ней закрыт.")
    if type(revision) is not int or revision < 1:
        abort(400, "Проверьте номер редакции.")
    if row["revision"] != revision:
        abort(409, "Запись уже изменилась. Обновите список перед решением.")
    return row


def _public(row):
    """Короткая карточка для отчёта. Внутренние комментарии о решении остаются в библиотеке."""
    entry = {key: row[key] for key in ("id", "kind", "topic", "term", "source", "basis",
                                        "valid_from", "valid_until", "decided_by", "decided_at")}
    entry.update(topic_label=TOPICS[row["topic"]], kind_label=KINDS[row["kind"]])
    return entry


def _catalog(db, user, day):
    rows = db.execute(f"""SELECT e.* FROM knowledge_entries e WHERE {_VISIBLE}
                          ORDER BY e.created_at DESC, e.id""", _args(user, day))
    grants = {}
    if user["role"] == "admin":
        for grant in db.execute("SELECT entry_id,reader_id FROM knowledge_readers"):
            grants.setdefault(grant["entry_id"], []).append(grant["reader_id"])
    entries = []
    for row in rows:
        item = _public(row)
        item.update(counterparty=row["counterparty"], state=_state(row, day), revision=row["revision"],
                    actions=_actions(row, user, day), mine=user["id"] == row["author_id"])
        if item["mine"] or user["role"] in REVIEWERS:
            for field in ("author", "created_at", "note", "revoked_by", "revoked_at", "revocation"):
                item[field] = row[field]
        if user["role"] == "admin" and item["state"] in ("active", "planned"):
            item.update(readers=grants.get(item["id"], []), author_id=row["author_id"])
        entries.append(item)
    return dict(today=day, entries=entries, topics=TOPICS, kinds=KINDS, reviewer=user["role"] in REVIEWERS)


def _decision(db, user, row, action, note, day):
    if action not in _actions(row, user, day):
        if user["role"] not in REVIEWERS and action != "withdraw":
            abort(403, "Для решения нужны права согласующего или администратора.")
        if row["author_id"] == user["id"] and action in ("approve", "reject"):
            abort(403, "Ваше предложение должен рассмотреть другой сотрудник.")
        abort(409, "Это действие недоступно. Проверьте статус и срок действия записи.")
    if action == "approve":
        overlap = db.execute("""
            SELECT 1 FROM knowledge_entries
            WHERE state='approved' AND counterparty=? AND topic=? AND kind=?
              AND valid_until>=? AND valid_from<=?
        """, (row["counterparty"], row["topic"], row["kind"], max(day, row["valid_from"]),
              row["valid_until"])).fetchone()
        if overlap:
            abort(409, "На этот период уже есть одобренная запись того же вида, темы и контрагента. "
                       "Проверьте сроки и действующую редакцию.")
    state, message = ACTIONS[action]
    values = (state, user["id"], user["name"], datetime.now(timezone.utc).isoformat(), note, row["id"])
    if action == "revoke":
        db.execute("""UPDATE knowledge_entries SET state=?, revoked_id=?, revoked_by=?, revoked_at=?,
                          revocation=?, revision=revision+1 WHERE id=?""", values)
        db.execute("DELETE FROM knowledge_readers WHERE entry_id=?", (row["id"],))
    else:
        db.execute("""UPDATE knowledge_entries SET state=?, decided_id=?, decided_by=?, decided_at=?,
                          note=?, revision=revision+1 WHERE id=?""", values)
    accounts.record(db, user["id"], f"{message} базы знаний № {row['id'][:8].upper()}")


def _share(db, user, row, readers, day):
    if user["role"] != "admin":
        abort(403, "Назначать доступ может только администратор.")
    if _state(row, day) not in ("active", "planned"):
        abort(409, "Доступ можно назначить только для одобренной записи с действующим или будущим сроком.")
    if (not isinstance(readers, list) or len(readers) > 200
            or not all(isinstance(uid, str) and 1 <= len(uid) <= 64 for uid in readers)
            or len(readers) != len(set(readers))):
        abort(400, "Проверьте список сотрудников.")
    eligible = {u[0] for u in db.execute(
        "SELECT id FROM users WHERE suspended=0 AND role='employee' AND id<>?", (row["author_id"],))}
    if set(readers) - eligible:
        abort(400, "Список сотрудников изменился. Откройте настройки доступа заново.")
    db.execute("DELETE FROM knowledge_readers WHERE entry_id=?", (row["id"],))
    db.executemany("INSERT INTO knowledge_readers(entry_id,reader_id) VALUES(?, ?)",
                   [(row["id"], uid) for uid in readers])
    db.execute("UPDATE knowledge_entries SET revision=revision+1 WHERE id=?", (row["id"],))
    accounts.record(db, user["id"], f"Изменён доступ к записи базы знаний № {row['id'][:8].upper()}")


def attach(db, actor, report, key):
    """Привязать снимок в момент сохранения. Даже одобренное исключение не снимает замечание."""
    code = counterparty(key)
    if not code:
        return
    user = _user(db)
    if actor != user["id"]:
        abort(401, "Учётная запись изменилась. Войдите заново.")
    day = today()
    rows = db.execute(f"""
        SELECT e.* FROM knowledge_entries e WHERE e.counterparty=:code AND e.state='approved'
          AND :day BETWEEN e.valid_from AND e.valid_until AND {_VISIBLE}
        ORDER BY e.topic, e.kind
    """, {**_args(user, day), "code": code})
    entries = []
    for row in rows:
        item = _public(row)
        codes = []
        for finding in report["findings"]:
            base = finding["code"].removeprefix("rule_")
            if LIMIT_TOPICS.get(base, base) == item["topic"]:
                codes.append(finding["code"])
        entries.append(dict(item, related=codes))
    report["knowledge"] = dict(counterparty=code, as_of=day, entries=entries)


def install(app, store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS knowledge_entries (
                id TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 1,
                author_id TEXT NOT NULL REFERENCES users(id), author TEXT NOT NULL, created_at TEXT NOT NULL,
                counterparty TEXT NOT NULL, topic TEXT NOT NULL, kind TEXT NOT NULL,
                term TEXT NOT NULL, source TEXT NOT NULL, basis TEXT NOT NULL,
                valid_from TEXT NOT NULL, valid_until TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','approved','revoked','rejected','withdrawn')),
                decided_id TEXT REFERENCES users(id), decided_by TEXT, decided_at TEXT, note TEXT,
                revoked_id TEXT REFERENCES users(id), revoked_by TEXT, revoked_at TEXT, revocation TEXT
            )
        """)
        db.execute("""CREATE INDEX IF NOT EXISTS ix_knowledge_match
                      ON knowledge_entries(counterparty, state, topic, kind, valid_until)""")
        db.execute("""CREATE TABLE IF NOT EXISTS knowledge_readers (
                      entry_id TEXT NOT NULL REFERENCES knowledge_entries(id) ON DELETE CASCADE,
                      reader_id TEXT NOT NULL REFERENCES users(id), PRIMARY KEY(entry_id, reader_id))""")

    @app.get("/api/knowledge")
    def knowledge_catalog():
        with store.connect() as db:
            return jsonify(_catalog(db, _user(db), today()))

    @app.get("/api/knowledge/codes")
    def knowledge_codes():
        with store.connect() as db:
            rows = db.execute(f"""
                SELECT DISTINCT e.counterparty FROM knowledge_entries e
                WHERE e.state='approved' AND :day BETWEEN e.valid_from AND e.valid_until AND {_VISIBLE}
                ORDER BY e.counterparty
            """, _args(_user(db), today()))
            return jsonify([row[0] for row in rows])

    @app.post("/api/knowledge")
    def propose_knowledge():
        with store.connect(write=True) as db:
            user, day = _user(db), today()
            fields = _proposal(request.get_json(), day)
            entry_id = str(uuid4())
            db.execute("""
                INSERT INTO knowledge_entries(
                  id, author_id, author, created_at, counterparty, kind, topic, term, source, basis,
                  valid_from, valid_until, state)
                VALUES(:id, :author_id, :author, :created_at, :counterparty, :kind, :topic, :term,
                       :source, :basis, :valid_from, :valid_until, 'pending')
            """, dict(fields, id=entry_id, author_id=user["id"], author=user["name"],
                      created_at=datetime.now(timezone.utc).isoformat()))
            accounts.record(db, user["id"], f"Предложена запись базы знаний № {entry_id[:8].upper()}")
            return jsonify(_catalog(db, user, day)), 201

    @app.post("/api/knowledge/<entry_id>/decision")
    def decide_knowledge(entry_id):
        data = _object(request.get_json(), {"revision", "action", "note"})
        action = data["action"]
        if not isinstance(action, str) or action not in ACTIONS:
            abort(400, "Выберите действие для записи.")
        note = _text(data["note"], "Комментарий к решению", 800)
        with store.connect(write=True) as db:
            user, day = _user(db), today()
            row = _entry(db, entry_id, data["revision"], user, day)
            _decision(db, user, row, action, note, day)
            return jsonify(_catalog(db, user, day))

    @app.put("/api/knowledge/<entry_id>/readers")
    def share_knowledge(entry_id):
        data = _object(request.get_json(), {"revision", "readers"})
        with store.connect(write=True) as db:
            user, day = _user(db), today()
            row = _entry(db, entry_id, data["revision"], user, day)
            _share(db, user, row, data["readers"], day)
            return jsonify(_catalog(db, user, day))

    @app.get("/api/knowledge/reports/<report_id>/status")
    def knowledge_status(report_id):
        # Для доступного отчёта показываем только актуальность его собственных ссылок.
        with store.connect() as db:
            user, day = _user(db), today()
            report = store._read(db, report_id, user["id"])
            if not report:
                abort(404, "Проверка не найдена.")
            result = {}
            for entry in report.get("knowledge", {}).get("entries", []):
                row = db.execute("SELECT state, valid_from, valid_until FROM knowledge_entries WHERE id=?",
                                 (entry["id"],)).fetchone()
                result[entry["id"]] = _state(row, day) if row else "unknown"
            return jsonify(today=day, states=result)
