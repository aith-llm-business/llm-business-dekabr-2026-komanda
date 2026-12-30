"""Персональные уведомления о текущих доступных проверках."""
from datetime import date, datetime, timezone
from uuid import uuid4

from flask import abort, jsonify, request

from . import accounts
from .validation import _object

EVENTS = frozenset({"assigned", "delegated", "advanced", "approved", "forward", "returned", "canceled", "comment"})
PAGE_SIZE = 50
# Повторная передача тому же сотруднику не должна возвращать в список
# старое назначение. Комментарии и история решений остаются доступными.
EVENT_SCOPE = """
    FROM notifications n JOIN reports r ON r.id=n.report_id
    WHERE n.recipient_id=:actor AND (r.owner_id=:actor OR r.assignee_id=:actor)
        AND (n.event NOT IN ('assigned','delegated') OR NOT EXISTS (
            SELECT 1 FROM notifications newer
            WHERE newer.report_id=n.report_id AND newer.recipient_id=n.recipient_id
                AND newer.event IN ('assigned','delegated') AND newer.rowid>n.rowid
        ))
"""


def _stamp():
    return datetime.now(timezone.utc).isoformat()


def notify(db, recipient_id, report_id, event):
    """Добавить событие в той же транзакции, что и изменение в проверке."""
    if event not in EVENTS:
        raise ValueError("Неизвестный тип уведомления.")
    db.execute("""
        INSERT INTO notifications(id, recipient_id, report_id, event, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (uuid4().hex, recipient_id, report_id, event, _stamp()))


def _overdue(db, actor):
    rows = db.execute("""
        SELECT s.route_id, s.position, s.title AS stage, s.due_on, r.id AS report_id,
               r.title, d.read_at
        FROM approval_routes a
        JOIN approval_stages s ON s.route_id=a.id AND s.position=a.active_index
        JOIN reports r ON r.id=a.report_id AND r.assignee_id=s.assignee_id
        LEFT JOIN notification_deadline_reads d ON d.recipient_id=:actor
            AND d.route_id=s.route_id AND d.position=s.position AND d.due_on=s.due_on
        WHERE a.status='active' AND r.decision='pending' AND s.due_on<:today
            AND (r.owner_id=:actor OR r.assignee_id=:actor)
        ORDER BY d.read_at IS NOT NULL, s.due_on, s.route_id, s.position
    """, {"actor": actor, "today": date.today().isoformat()})
    return {
        f"due:{row['route_id']}:{row['position']}:{row['due_on']}": dict(row)
        for row in rows
    }


def _inbox(db, actor):
    overdue = _overdue(db, actor)
    pending_days = sum(row["read_at"] is None for row in overdue.values())
    counts = db.execute(
        "SELECT count(*), count(*)-count(n.read_at) " + EVENT_SCOPE,
        {"actor": actor},
    ).fetchone()
    items = [
        dict(id=key, event="overdue", title=row["title"], stage=row["stage"], report_id=row["report_id"],
             due_on=row["due_on"], read=bool(row["read_at"]))
        for key, row in list(overdue.items())[:PAGE_SIZE]
    ]
    rows = db.execute("""
        SELECT n.id, n.event, r.title, n.report_id, n.created_at, n.read_at
    """ + EVENT_SCOPE + """
        ORDER BY n.read_at IS NOT NULL, n.created_at DESC, n.rowid DESC LIMIT :limit
    """, {"actor": actor, "limit": PAGE_SIZE})
    items.extend(dict(id=row["id"], event=row["event"], title=row["title"],
                      report_id=row["report_id"], created_at=row["created_at"],
                      read=bool(row["read_at"])) for row in rows)
    # Прочитанная просрочка остаётся напоминанием, а новые сообщения не теряются за ней.
    items.sort(key=lambda item: item["read"])
    return dict(items=items[:PAGE_SIZE], unread=counts[1]+pending_days, total=counts[0]+len(overdue))


def _mark_read(db, actor, notice_id):
    stamp = _stamp()
    overdue = _overdue(db, actor)
    selected = overdue.values() if notice_id is None else []
    if notice_id in overdue:
        selected = [overdue[notice_id]]
    db.executemany("""
        INSERT INTO notification_deadline_reads(recipient_id, route_id, position, due_on, read_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(recipient_id, route_id, position, due_on) DO NOTHING
    """, ((actor, row["route_id"], row["position"], row["due_on"], stamp) for row in selected))
    if notice_id in overdue:
        return
    cursor = db.execute("""
        UPDATE notifications SET read_at=COALESCE(read_at,:stamp)
        WHERE id IN (SELECT n.id """ + EVENT_SCOPE + """ AND (:id IS NULL OR n.id=:id))
    """, {"actor":actor, "stamp":stamp, "id":notice_id})
    if notice_id is not None and not cursor.rowcount:
        abort(404, "Уведомление недоступно.")


def install(app, store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY,
                recipient_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                report_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                event TEXT NOT NULL,
                created_at TEXT NOT NULL,
                read_at TEXT
            )
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS ix_notification_recipient
            ON notifications(recipient_id, created_at DESC)
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS ix_notification_report ON notifications(report_id)
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS notification_deadline_reads (
                recipient_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                route_id INTEGER NOT NULL REFERENCES approval_routes(id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                due_on TEXT NOT NULL,
                read_at TEXT NOT NULL,
                PRIMARY KEY(recipient_id, route_id, position, due_on)
            )
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS ix_notification_deadline_route
            ON notification_deadline_reads(route_id)
        """)

    @app.get("/api/notifications")
    def list_notifications():
        with store.connect() as db:
            actor = accounts.require_user(db)["id"]
            return jsonify(_inbox(db, actor))

    @app.post("/api/notifications/read")
    def read_notifications():
        notice_id = _object(request.get_json(), {"id"})["id"]
        if notice_id is not None and (not isinstance(notice_id, str) or not 1 <= len(notice_id) <= 80):
            abort(400, "Выберите уведомление.")
        with store.connect(write=True) as db:
            actor = accounts.require_user(db)["id"]
            _mark_read(db, actor, notice_id)
            return jsonify(_inbox(db, actor))
