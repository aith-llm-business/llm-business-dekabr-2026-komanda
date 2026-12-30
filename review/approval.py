"""Последовательное согласование одной редакции договора."""
from datetime import date, datetime, timezone

from flask import abort, jsonify, request

from . import accounts
from .validation import _object, _text

MAX_STAGES = 5
ROUTE_CONFLICT = "Проверка изменилась. Откройте свежую версию и повторите действие."
REVIEWER_ROLES = {"admin", "approver"}


def _stamp():
    return datetime.now(timezone.utc).isoformat()


def _route(db, report_id):
    return db.execute("SELECT * FROM approval_routes WHERE report_id=?", (report_id,)).fetchone()


def describe(db, report_id):
    route = _route(db, report_id)
    if route is None:
        return None
    today = date.today().isoformat()
    rows = db.execute("""
        SELECT s.position, s.title, s.assignee_id, u.name AS assignee_name, s.due_on,
               s.status, s.comment, s.completed_at, u.role, u.suspended
        FROM approval_stages s JOIN users u ON u.id=s.assignee_id
        WHERE s.route_id=? ORDER BY s.position
    """, (route["id"],))
    stages = []
    for row in rows:
        stage = dict(row)
        role, suspended = stage.pop("role"), stage.pop("suspended")
        stage["available"] = role in REVIEWER_ROLES and not suspended
        stage["overdue"] = bool(
            stage["status"] == "active" and stage["due_on"] and stage["due_on"] < today
        )
        stages.append(stage)
    return {
        "status": route["status"], "active_index": route["active_index"],
        "started_at": route["started_at"], "completed_at": route["completed_at"], "stages": stages,
    }


def _approver(db, target, owner_id):
    _text(target, "Согласующий", 128)
    if target == owner_id:
        abort(400, "Выберите сотрудника, который не является владельцем договора.")
    reviewer = db.execute("SELECT name, role, suspended FROM users WHERE id=?", (target,)).fetchone()
    if reviewer is None or reviewer["suspended"] or reviewer["role"] not in REVIEWER_ROLES:
        abort(409, "Выбранный согласующий недоступен. Обновите список сотрудников.")
    return reviewer


def _stage_input(db, body, owner):
    if not isinstance(body, list) or not 1 <= len(body) <= MAX_STAGES:
        abort(400, f"Укажите от одного до {MAX_STAGES} этапов.")
    previous_due = date.today().isoformat()
    used = set()
    stages = []
    for stage in body:
        item = _object(stage, {"title", "assignee_id", "due_on"})
        title = _text(item["title"], "Название этапа", 100)
        if not title.isprintable():
            abort(400, "Введите название этапа одной строкой.")
        reviewer = item["assignee_id"]
        _approver(db, reviewer, owner)
        if reviewer in used:
            abort(400, "Для каждого этапа выберите отдельного согласующего.")
        used.add(reviewer)
        due_on = item["due_on"]
        if due_on is not None:
            if not isinstance(due_on, str) or len(due_on) != 10:
                abort(400, "Укажите срок этапа в формате ГГГГ-ММ-ДД.")
            try:
                due = date.fromisoformat(due_on)
            except ValueError:
                abort(400, "Укажите действительную дату этапа.")
            if due.isoformat() != due_on or due_on < previous_due:
                abort(400, "Сроки должны идти по порядку, начиная с сегодняшнего дня.")
            previous_due = due_on
        stages.append((title, reviewer, due_on))
    return stages


def _read(store, db, report_id, actor, revision):
    report = store._read(db, report_id, actor)
    if report is None:
        abort(404, "Проверка не найдена.")
    if report["next_id"] or type(revision) is not int or report["revision"] != revision:
        abort(409, ROUTE_CONFLICT)
    return report


def _update_report(store, db, report, assignee, *, decision=None, comment=None):
    if decision is not None:
        report["decision"] = decision
    if comment is not None:
        report["comment"] = comment
    report["revision"] += 1
    db.execute("""
        UPDATE reports SET assignee_id=:assignee, decision=:decision,
                           revision=:revision, snapshot=:snapshot WHERE id=:id
    """, {**store._values(report), "assignee": assignee})


def _reassign(db, route, position, target, owner_id):
    if type(position) is not int or not route["active_index"] <= position < MAX_STAGES:
        abort(400, "Выберите текущий или следующий этап.")
    stage = db.execute("""
        SELECT status, assignee_id FROM approval_stages WHERE route_id=? AND position=?
    """, (route["id"], position)).fetchone()
    if stage is None or stage["status"] not in {"active", "waiting"}:
        abort(400, "Выберите открытый этап.")
    _approver(db, target, owner_id)
    if stage["assignee_id"] == target:
        abort(400, "Выберите другого согласующего.")
    if db.execute("""
        SELECT 1 FROM approval_stages WHERE route_id=? AND position<>? AND assignee_id=?
    """, (route["id"], position, target)).fetchone():
        abort(400, "Этот сотрудник уже назначен на другой этап.")
    db.execute("""
        UPDATE approval_stages SET assignee_id=? WHERE route_id=? AND position=?
    """, (target, route["id"], position))


def _close(db, route, status, stage_status, comment, stamp):
    db.execute("""
        UPDATE approval_routes SET status=?, active_index=NULL, completed_at=? WHERE id=?
    """, (status, stamp, route["id"]))
    db.execute("""
        UPDATE approval_stages SET status=?, comment=?, completed_at=?
        WHERE route_id=? AND status='active'
    """, (stage_status, comment, stamp, route["id"]))
    db.execute("""
        UPDATE approval_stages SET status='cancelled' WHERE route_id=? AND status='waiting'
    """, (route["id"],))


def install(app, store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS approval_routes (
                id INTEGER PRIMARY KEY,
                report_id TEXT NOT NULL UNIQUE REFERENCES reports(id) ON DELETE CASCADE,
                status TEXT NOT NULL CHECK(status IN ('active','approved','returned','cancelled')),
                active_index INTEGER,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                CHECK ((status = 'active' AND active_index IS NOT NULL AND completed_at IS NULL)
                    OR (status <> 'active' AND active_index IS NULL AND completed_at IS NOT NULL))
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS approval_stages (
                route_id INTEGER NOT NULL REFERENCES approval_routes(id) ON DELETE CASCADE,
                position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 4),
                title TEXT NOT NULL,
                assignee_id TEXT NOT NULL REFERENCES users(id),
                due_on TEXT,
                status TEXT NOT NULL CHECK(status IN ('waiting','active','approved','returned','cancelled')),
                comment TEXT NOT NULL DEFAULT '',
                completed_at TEXT,
                PRIMARY KEY(route_id, position),
                UNIQUE(route_id, assignee_id)
            )
        """)
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_approval_active ON approval_stages(route_id) WHERE status='active'")

    @app.post("/api/reports/<report_id>/approval")
    def start_approval(report_id):
        from .notifications import notify

        payload = _object(request.get_json(), {"revision", "stages"})
        with store.connect(write=True) as db:
            actor = accounts.require_user(db)["id"]
            report = _read(store, db, report_id, actor, payload["revision"])
            if report["owner_id"] != actor:
                abort(403, "Только владелец может настроить согласование.")
            if report.get("approval"):
                abort(409, "Маршрут уже есть. Для нового маршрута создайте новую версию договора.")
            if report["assignee_id"] or report["decision"] != "pending":
                abort(409, "Для маршрута нужна открытая проверка без согласующего.")
            stages = _stage_input(db, payload["stages"], actor)
            route_id = db.execute("""
                INSERT INTO approval_routes(report_id,status,active_index,started_at) VALUES (?,'active',0,?)
            """, (report_id, _stamp())).lastrowid
            db.executemany("""
                INSERT INTO approval_stages(route_id,position,title,assignee_id,due_on,status)
                VALUES (?,?,?,?,?,?)
            """, ((route_id, index, *stage, "active" if index == 0 else "waiting")
                  for index, stage in enumerate(stages)))
            first = stages[0][1]
            _update_report(store, db, report, first)
            accounts.record(db, actor, "Запущено согласование по этапам", report_id)
            notify(db, first, report_id, "assigned")
            return jsonify(store._read(db, report_id, actor))

    @app.post("/api/reports/<report_id>/approval/action")
    def approval_action(report_id):
        from .notifications import notify

        payload = request.get_json()
        if not isinstance(payload, dict) or type(payload.get("action")) is not str:
            abort(400, "Выберите действие по согласованию.")
        action = payload["action"]
        keys = {"revision", "action"}
        if action == "reassign":
            keys.add("assignee_id")
            if "stage_index" in payload:
                keys.add("stage_index")
        elif action in {"approve", "return", "cancel"}:
            if "comment" in payload or action == "return":
                keys.add("comment")
        else:
            abort(400, "Выберите действие по согласованию.")
        _object(payload, keys)
        comment = _text(payload.get("comment", ""), "Комментарий к этапу", 2000, required=action == "return")
        with store.connect(write=True) as db:
            user = accounts.require_user(db)
            actor = user["id"]
            report = _read(store, db, report_id, actor, payload["revision"])
            route = _route(db, report_id)
            if route is None or route["status"] != "active":
                abort(409, "Этот маршрут уже завершён или не был запущен.")
            owner = report["owner_id"]
            stage = db.execute("""
                SELECT * FROM approval_stages WHERE route_id=? AND position=? AND status='active'
            """, (route["id"], route["active_index"])).fetchone()
            if stage is None or stage["assignee_id"] != report["assignee_id"] or report["decision"] != "pending":
                abort(409, "Маршрут требует проверки владельцем.")
            if action in {"cancel", "reassign"} and actor != owner:
                abort(403, "Изменить или отменить маршрут может только владелец.")
            if action in {"approve", "return"} and (actor != stage["assignee_id"] or user["role"] not in REVIEWER_ROLES):
                abort(403, "Решение может принять только текущий согласующий.")

            stamp = _stamp()
            decision, final_comment = None, None
            assignee = report["assignee_id"]
            recipient, event = None, None
            assigned_next = False
            if action == "reassign":
                assignee_id = payload["assignee_id"]
                position = payload.get("stage_index", stage["position"])
                _reassign(db, route, position, assignee_id, owner)
                if position == stage["position"]:
                    assignee = assignee_id
                    recipient, event = assignee_id, "assigned"
                log = f"Изменён согласующий на этапе {position + 1}"
            elif action == "cancel":
                _close(db, route, "cancelled", "cancelled", comment, stamp)
                assignee = None
                log = "Согласование отменено"
            elif action == "return":
                _close(db, route, "returned", "returned", comment, stamp)
                assignee, decision, final_comment = None, "return", comment
                recipient, event = owner, "returned"
                log = f"Этап {stage['position'] + 1} — возвращено на доработку"
            else:
                if any(item["status"] == "pending" for item in report["findings"]):
                    abort(400, "Перед завершением этапа рассмотрите все замечания.")
                next_position = stage["position"] + 1
                following = db.execute("""
                    SELECT assignee_id, status FROM approval_stages WHERE route_id=? AND position=?
                """, (route["id"], next_position)).fetchone()
                if following is None:
                    _close(db, route, "approved", "approved", comment, stamp)
                    # Пустой ответ тоже заменяет комментарий к прежнему решению.
                    assignee, decision, final_comment = None, "forward", comment
                    recipient, event = owner, "approved"
                    log = "Все этапы согласованы"
                else:
                    if following["status"] != "waiting":
                        abort(409, ROUTE_CONFLICT)
                    _approver(db, following["assignee_id"], owner)
                    db.execute("""
                        UPDATE approval_stages SET status='approved', comment=?, completed_at=?
                        WHERE route_id=? AND position=?
                    """, (comment, stamp, route["id"], stage["position"]))
                    db.execute("""
                        UPDATE approval_stages SET status='active' WHERE route_id=? AND position=?
                    """, (route["id"], next_position))
                    db.execute("UPDATE approval_routes SET active_index=? WHERE id=?", (next_position, route["id"]))
                    assignee = following["assignee_id"]
                    recipient, event = owner, "advanced"
                    assigned_next = True
                    log = f"Завершён этап {stage['position'] + 1}. Открыт этап {next_position + 1}"

            _update_report(store, db, report, assignee, decision=decision, comment=final_comment)
            accounts.record(db, actor, log, report_id)
            if assigned_next:
                notify(db, assignee, report_id, "assigned")
            if recipient is not None:
                notify(db, recipient, report_id, event)
            if actor not in {owner, assignee}:
                return jsonify(access_revoked=True)
            return jsonify(store._read(db, report_id, actor))
