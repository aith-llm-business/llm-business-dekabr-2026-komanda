"""Личная библиотека, незаконченная проверка и сравнение соседних редакций."""
from datetime import datetime, timezone
from uuid import uuid4

from flask import abort, g, jsonify, request

from . import accounts, documents
from .validation import _inputs, _object, _text


def _comparison(previous, current):
    # Ключ условия остаётся тем же при перестановке пунктов и изменении их номеров.
    before, after = previous["findings"], current["findings"]
    before_codes = {item["code"] for item in before}
    after_codes = {item["code"] for item in after}
    return {
        "parent_id": previous["id"], "version": current["version"],
        "previous_title": previous["title"], "previous_inputs": previous["inputs"],
        "added": [item for item in after if item["code"] not in before_codes],
        "remaining": [item for item in after if item["code"] in before_codes],
        "resolved": [item for item in before if item["code"] not in after_codes],
    }


def install(app, store):
    from . import policies

    with store.connect(write=True) as db:
        db.execute("CREATE INDEX IF NOT EXISTS ix_events_report ON events(report_id, id DESC)")

    @app.get("/api/library")
    def list_documents():
        with store.connect() as db:
            actor = accounts.require_user(db)["id"]
            return jsonify(policies.catalog(db, actor, all_documents=request.args.get("editions")=="1"))

    @app.post("/api/library")
    def add_document():
        data = request.get_json()
        dated = isinstance(data, dict) and "effective" in data
        _object(data, {"kind", "title", "text"} | ({"effective"} if dated else set()))
        effective = policies._effective(data["effective"],initial=True) if dated else policies.today()
        if data["kind"] not in ("template", "policy"):
            abort(400, "Выберите шаблон или регламент.")
        title, text = policies._material(data["title"], data["text"])
        item = dict(id=str(uuid4()), kind=data["kind"], title=title, text=text,
                    created_at=datetime.now(timezone.utc).isoformat())
        with store.connect(write=True) as db:
            actor = accounts.require_user(db)["id"]
            db.execute("""
                INSERT INTO library(id,owner_id,kind,title,text,created_at)
                VALUES (:id,:owner,:kind,:title,:text,:created_at)
            """, {**item, "owner": actor})
            policies._save_edition(db, item["id"], 1, effective, title, text, item["created_at"])
            accounts.record(db, actor, "Документ добавлен в личную библиотеку")
            if request.args.get("editions")=="1":
                return jsonify(policies.catalog(db,actor,all_documents=True)), 201
        return jsonify(item), 201

    @app.delete("/api/library/<item_id>")
    def remove_document(item_id):
        with store.connect(write=True) as db:
            actor = accounts.require_user(db)["id"]
            if "revision" in request.args:
                latest = db.execute("""
                    SELECT MAX(v.revision) FROM library_versions v JOIN library l ON v.document_id=l.id
                    WHERE l.id=? AND l.owner_id=?
                """,(item_id,actor)).fetchone()[0]
                if latest is None:
                    abort(404)
                policies._check_revision(request.args.get("revision",type=int),latest)
            deleted = db.execute("DELETE FROM library WHERE id=? AND owner_id=?", (item_id, actor))
            if not deleted.rowcount:
                abort(404, "Документ не найден в личной библиотеке.")
            accounts.record(db, actor, "Документ удалён из личной библиотеки")
        return jsonify(ok=True)

    @app.get("/api/draft")
    def current_draft():
        with store.connect() as db:
            return jsonify(store.get_draft(db, accounts.require_user(db)["id"]))

    @app.put("/api/draft")
    def save_draft():
        body = _object(request.get_json(), {"revision", "inputs", "parent_id"})
        data = _inputs(body["inputs"], draft=True)
        return jsonify(store.put_draft(g.user["id"], body["revision"], body["parent_id"], data))

    @app.delete("/api/draft")
    def discard_draft():
        body = _object(request.get_json(), {"revision"})
        return jsonify(store.put_draft(g.user["id"], body["revision"]))

    @app.get("/api/reports/<report_id>/comparison")
    def compare_reports(report_id):
        with store.connect() as db:
            actor = accounts.require_user(db)["id"]
            current = store._read(db, report_id, actor)
            if not current or not current["parent_id"] or current["owner_id"] != actor:
                abort(404, "Нет предыдущей версии для сравнения.")
            previous = store._read(db, current["parent_id"], actor)
            if not previous or previous["owner_id"] != actor:
                abort(404)
            from .amendments import follow_up
            return jsonify(**_comparison(previous, current), amendments=follow_up(previous,current))

    @app.get("/api/reports/<report_id>/activity")
    def report_activity(report_id):
        with store.connect() as db:
            actor = accounts.require_user(db)["id"]
            if not store._read(db, report_id, actor):
                abort(404)
            rows = db.execute("""
                SELECT at, actor, action FROM events WHERE report_id=? ORDER BY id DESC LIMIT 100
            """, (report_id,))
            return jsonify([dict(row) for row in rows])
