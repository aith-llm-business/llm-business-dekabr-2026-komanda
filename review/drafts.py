"""Независимые черновики владельца. Старый одиночный слот обслуживает workspace."""

from datetime import datetime, timezone
import json
import re
from uuid import uuid4

from flask import abort, jsonify, request

from . import accounts
from .validation import _inputs, _object


def check(db, user_id, draft_id, revision, parent_id, *, consume=False):
    """Проверка перед обработкой и повторная сверка в транзакции создания отчёта."""
    from .storage import DRAFT_CONFLICT

    if not isinstance(draft_id, str) or not re.fullmatch(r"[a-f0-9]{32}", draft_id):
        abort(400, "Укажите черновик.")
    if type(revision) is not int or revision < 1:
        abort(400, "Укажите номер редакции черновика.")
    row = db.execute(
        "SELECT revision, parent_id FROM named_drafts WHERE id=? AND owner_id=?",
        (draft_id, user_id),
    ).fetchone()
    if not row:
        abort(404, "Черновик недоступен. Обновите список.")
    if row["revision"] != revision or (parent_id is not None and row["parent_id"] != parent_id):
        abort(409, DRAFT_CONFLICT)
    if consume:
        # Используется исключительно внутри BEGIN IMMEDIATE. Откат вставки
        # отчёта автоматически вернёт незавершённый черновик владельцу.
        db.execute("DELETE FROM named_drafts WHERE id=? AND owner_id=?", (draft_id, user_id))


def _read(db, owner, draft_id):
    row = db.execute(
        "SELECT id, revision, parent_id, inputs, updated_at FROM named_drafts WHERE id=? AND owner_id=?",
        (draft_id, owner),
    ).fetchone()
    if not row:
        abort(404, "Черновик недоступен. Обновите список.")
    return {**row, "inputs": json.loads(row["inputs"])}


def install(app, store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS named_drafts (
                id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id),
                revision INTEGER NOT NULL, parent_id TEXT REFERENCES reports(id),
                title TEXT NOT NULL, inputs TEXT NOT NULL, updated_at TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS ix_named_drafts ON named_drafts(owner_id, updated_at DESC)")

    @app.get("/api/drafts")
    def list_drafts():
        with store.connect() as db:
            owner = accounts.require_user(db)["id"]
            rows = db.execute("""
                SELECT id, revision, title, parent_id, updated_at
                FROM named_drafts WHERE owner_id=? ORDER BY updated_at DESC, id
            """, (owner,))
            return jsonify([dict(row) for row in rows])

    @app.get("/api/drafts/<draft_id>")
    def open_draft(draft_id):
        with store.connect() as db:
            return jsonify(_read(db, accounts.require_user(db)["id"], draft_id))

    @app.post("/api/drafts")
    @app.put("/api/drafts/<draft_id>")
    def write_draft(draft_id=None):
        keys = {"inputs", "parent_id"}
        if draft_id is not None:
            keys.add("revision")
        body = _object(request.get_json(), keys)
        data = _inputs(body["inputs"], draft=True)
        parent = body["parent_id"]
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False)
        with store.connect(write=True) as db:
            owner = accounts.require_user(db)["id"]
            stamp = datetime.now(timezone.utc).isoformat()
            if draft_id is not None:
                # Сохранение может изменить связь, в том числе вернуть её после
                # автосохранения отдельной проверки. Для отправки отчёта связь
                # по-прежнему должна совпадать с уже сохранённой.
                check(db, owner, draft_id, body["revision"], None)
            store._new_version(db, owner, parent)
            if draft_id is None:
                draft_id = uuid4().hex
                db.execute("""
                    INSERT INTO named_drafts (id, owner_id, revision, parent_id, title, inputs, updated_at)
                    VALUES (?, ?, 1, ?, ?, ?, ?)
                """, (draft_id, owner, parent, data["title"], raw, stamp))
                accounts.record(db, owner, "Создан черновик проверки")
                return jsonify(_read(db, owner, draft_id)), 201
            db.execute("""
                UPDATE named_drafts SET revision=revision+1, parent_id=?, title=?, inputs=?, updated_at=?
                WHERE id=? AND owner_id=?
            """, (parent, data["title"], raw, stamp, draft_id, owner))
            return jsonify(_read(db, owner, draft_id))

    @app.delete("/api/drafts/<draft_id>")
    def remove_draft(draft_id):
        body = _object(request.get_json(), {"revision"})
        with store.connect(write=True) as db:
            owner = accounts.require_user(db)["id"]
            check(db, owner, draft_id, body["revision"], None, consume=True)
            accounts.record(db, owner, "Удалён черновик проверки")
            return jsonify(ok=True)
