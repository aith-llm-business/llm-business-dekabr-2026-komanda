"""Обсуждения абзацев принадлежат конкретному снимку договора."""

from datetime import datetime, timezone
import re
from uuid import uuid4

from flask import abort, jsonify, request

from . import accounts
from .validation import _object, _text

MAX_TEXT = 2000
MAX_POSTS = 300


def _access(db, store, report_id, *, write=False):
    user = accounts.require_user(db)
    report = store._read(db, report_id, user["id"])
    if report is None:
        abort(404, "Проверка недоступна.")
    # Соседние версии скрыты от согласующего. Для проверки права записи
    # учитываем их независимо от представления отчёта.
    archived = db.execute(
        "SELECT 1 FROM reports WHERE parent_id=? LIMIT 1", (report_id,),
    ).fetchone()
    can_write = not archived and report["decision"] == "pending"
    if write and not can_write:
        abort(409, "Комментарии этой версии доступны только для чтения.")
    return user, report, bool(can_write)


def _threads(db, report, user, can_write):
    rows = db.execute("""
        SELECT id, line, author_id, resolved, revision, updated_at
        FROM contract_comment_threads WHERE report_id=? ORDER BY line
    """, (report["id"],))
    threads = {}
    for row in rows:
        item = dict(row)
        author = item.pop("author_id")
        item["resolved"] = bool(item["resolved"])
        item["can_resolve"] = can_write and user["id"] in (author, report["owner_id"])
        item["posts"] = []
        threads[item["id"]] = item

    for row in db.execute("""
        SELECT p.id, p.thread_id, p.author_name AS name, p.text, p.created_at
        FROM contract_comment_posts p
        JOIN contract_comment_threads t ON t.id=p.thread_id
        WHERE t.report_id=? ORDER BY p.rowid
    """, (report["id"],)):
        post = dict(row)
        threads[post.pop("thread_id")]["posts"].append(post)

    count = sum(len(item["posts"]) for item in threads.values())
    return dict(can_write=can_write and count < MAX_POSTS, limit_reached=count >= MAX_POSTS,
                threads=list(threads.values()))


def _thread(db, report_id, thread_id):
    return db.execute("""
        SELECT id, author_id, resolved, revision FROM contract_comment_threads
        WHERE id=? AND report_id=?
    """, (thread_id, report_id)).fetchone()


def _now():
    return datetime.now(timezone.utc).isoformat()


def install(app, store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS contract_comment_threads (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                line INTEGER NOT NULL CHECK(line>=0),
                author_id TEXT NOT NULL REFERENCES users(id),
                resolved INTEGER NOT NULL CHECK(resolved IN (0,1)),
                revision INTEGER NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (report_id, line)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS contract_comment_posts (
                id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL REFERENCES contract_comment_threads(id) ON DELETE CASCADE,
                author_id TEXT NOT NULL REFERENCES users(id),
                author_name TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS ix_contract_comments_thread
            ON contract_comment_posts(thread_id)
        """)

    @app.get("/api/reports/<report_id>/comments")
    def list_contract_comments(report_id):
        with store.connect() as db:
            user, report, can_write = _access(db, store, report_id)
            return jsonify(_threads(db, report, user, can_write))

    @app.post("/api/reports/<report_id>/comments")
    def add_contract_comment(report_id):
        raw = request.get_json()
        reply = isinstance(raw, dict) and "thread_id" in raw
        fields = {"thread_id", "text"} if reply else {"line", "text"}
        data = _object(raw, fields)
        text = _text(data["text"], "Комментарий", MAX_TEXT)
        with store.connect(write=True) as db:
            user, report, _ = _access(db, store, report_id, write=True)
            count, = db.execute("""
                SELECT COUNT(*) FROM contract_comment_posts p
                JOIN contract_comment_threads t ON t.id=p.thread_id
                WHERE t.report_id=?
            """, (report_id,)).fetchone()
            if count >= MAX_POSTS:
                abort(409, "Достигнут предел комментариев этой версии.")
            created = _now()
            if reply:
                thread_id = _text(data["thread_id"], "Обсуждение", 32)
                thread = _thread(db, report_id, thread_id)
                if thread is None:
                    abort(404, "Обсуждение недоступно.")
                if thread["resolved"]:
                    abort(409, "Обсуждение закрыто.")
                db.execute("""
                    UPDATE contract_comment_threads SET revision=revision+1, updated_at=? WHERE id=?
                """, (created, thread_id))
            else:
                index = data["line"]
                lines = re.split(r"\r?\n", report["inputs"]["contract"])
                if type(index) is not int or not 0 <= index < len(lines) or not lines[index].strip():
                    abort(400, "Выберите абзац в этой версии договора.")
                if db.execute("""
                    SELECT 1 FROM contract_comment_threads WHERE report_id=? AND line=?
                """, (report_id, index)).fetchone():
                    abort(409, "Обсуждение уже открыто. Обновите его, чтобы ответить.")
                thread_id = uuid4().hex
                db.execute("""
                    INSERT INTO contract_comment_threads
                    (id, report_id, line, author_id, resolved, revision, updated_at)
                    VALUES (?, ?, ?, ?, 0, 1, ?)
                """, (thread_id, report_id, index, user["id"], created))

            db.execute("""
                INSERT INTO contract_comment_posts (id, thread_id, author_id, author_name, text, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (uuid4().hex, thread_id, user["id"], user["name"], text, created))
            accounts.record(db, user["id"], "Добавлен комментарий к абзацу договора", report_id)
            recipient = report["assignee_id"] if user["id"] == report["owner_id"] else report["owner_id"]
            if recipient and recipient != user["id"]:
                from .notifications import notify
                notify(db, recipient, report_id, "comment")
            return jsonify(_threads(db, report, user, True)), 201

    @app.patch("/api/reports/<report_id>/comments/<thread_id>")
    def resolve_contract_comments(report_id, thread_id):
        data = _object(request.get_json(), {"revision", "resolved"})
        if type(data["revision"]) is not int or type(data["resolved"]) is not bool:
            abort(400, "Обновите обсуждение и повторите действие.")
        with store.connect(write=True) as db:
            user, report, _ = _access(db, store, report_id, write=True)
            thread = _thread(db, report_id, thread_id)
            if thread is None:
                abort(404, "Обсуждение недоступно.")
            if user["id"] not in (thread["author_id"], report["owner_id"]):
                abort(403, "Обсуждение может закрыть или открыть его автор либо владелец договора.")
            if thread["revision"] != data["revision"]:
                abort(409, "Обсуждение изменилось. Обновите его.")
            if bool(thread["resolved"]) != data["resolved"]:
                db.execute("""
                    UPDATE contract_comment_threads
                    SET resolved=?, revision=revision+1, updated_at=? WHERE id=?
                """, (data["resolved"], _now(), thread_id))
                action = "Закрыто обсуждение абзаца" if data["resolved"] else "Открыто обсуждение абзаца"
                accounts.record(db, user["id"], action, report_id)
            return jsonify(_threads(db, report, user, True))
