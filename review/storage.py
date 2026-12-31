"""Снимки договоров, права доступа и история назначений на этом компьютере."""

from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlcipher3 as sqlite3

from flask import abort

from . import accounts, approval, drafts, notifications
from .database import connect as connect_store, initialize
from .validation import _text


DRAFT_CONFLICT = "Черновик изменился в другой вкладке. Откройте сохранённый черновик заново."
ARCHIVED = "У договора уже есть следующая версия. Откройте её в истории."
# Не выдаём соседние редакции сотруднику, которому передали только один снимок.
LINKS = """
    r.version,
    CASE WHEN r.owner_id=:actor THEN r.parent_id END AS parent_id,
    CASE WHEN r.owner_id=:actor THEN n.id END AS next_id
"""
REPORT_TABLES = """
    FROM reports r JOIN users o ON o.id=r.owner_id
    LEFT JOIN users a ON a.id=r.assignee_id
    LEFT JOIN reports n ON n.parent_id=r.id AND n.owner_id=r.owner_id
    WHERE (r.owner_id=:actor OR r.assignee_id=:actor)
"""


class ReportStore:
    def __init__(self, path: Path):
        self.path = path
        initialize(path)
        with closing(connect_store(path)) as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, title TEXT NOT NULL,
                    mode TEXT NOT NULL, decision TEXT NOT NULL, revision INTEGER NOT NULL,
                    count INTEGER NOT NULL, reviewed INTEGER NOT NULL, snapshot TEXT NOT NULL
                )
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(reports)")}
            # Старые записи остаются закрыты до первой локальной регистрации.
            for field in ("owner_id", "assignee_id"):
                if field not in columns:
                    db.execute(f"ALTER TABLE reports ADD COLUMN {field} TEXT REFERENCES users(id)")
                db.execute(f"CREATE INDEX IF NOT EXISTS ix_{field} ON reports({field}, created_at DESC)")

            if "version" not in columns:
                db.execute("ALTER TABLE reports ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
            if "parent_id" not in columns:
                db.execute("ALTER TABLE reports ADD COLUMN parent_id TEXT REFERENCES reports(id)")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_parent ON reports(parent_id) WHERE parent_id IS NOT NULL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS library (
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id),
                    kind TEXT NOT NULL CHECK(kind IN ('template','policy')),
                    title TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS ix_library ON library(owner_id, created_at DESC)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS drafts (
                    owner_id TEXT PRIMARY KEY REFERENCES users(id), revision INTEGER NOT NULL,
                    parent_id TEXT REFERENCES reports(id), inputs TEXT, updated_at TEXT
                )
            """)

    @contextmanager
    def connect(self, write=False):
        with closing(connect_store(self.path, timeout=8)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def _values(report: dict) -> dict:
        # Имена и права берём только из актуальных таблиц, не из сохранённого снимка.
        snapshot = {k: v for k, v in report.items()
                    if k not in ("owner_id", "owner_name", "assignee_id", "assignee_name",
                                 "parent_id", "next_id", "version", "approval")}
        return {
            "id": report["id"], "created_at": report["created_at"],
            "title": report["title"], "mode": report["mode"],
            "decision": report["decision"], "revision": report["revision"],
            "count": len(report["findings"]),
            "reviewed": sum(f["status"] != "pending" for f in report["findings"]),
            "snapshot": json.dumps(snapshot, ensure_ascii=False, allow_nan=False),
        }

    def empty_workspace(self):
        with self.connect() as db:
            return not db.execute("SELECT 1 FROM users UNION ALL SELECT 1 FROM reports LIMIT 1").fetchone()

    @staticmethod
    def _new_version(db, user_id, parent_id):
        if parent_id is None:
            return 1
        _text(parent_id, "Исходная проверка", 128)
        row = db.execute("""
            SELECT r.version, r.assignee_id, n.id AS next_id FROM reports r
            LEFT JOIN reports n ON n.parent_id=r.id
            WHERE r.id=? AND r.owner_id=?
        """, (parent_id, user_id)).fetchone()
        if not row:
            abort(404, "Исходная проверка не найдена.")
        if row["next_id"]:
            abort(409, ARCHIVED)
        if row["assignee_id"]:
            abort(409, "Перед повторной проверкой отзовите назначение согласующего.")
        return row["version"] + 1

    @staticmethod
    def get_draft(db, user_id):
        row = db.execute("""
            SELECT revision, parent_id, inputs, updated_at FROM drafts WHERE owner_id=?
        """, (user_id,)).fetchone()
        if not row:
            return dict(revision=0, parent_id=None, inputs=None, updated_at=None)
        return {**row, "inputs": json.loads(row["inputs"]) if row["inputs"] else None}

    @staticmethod
    def _check_revision(db, user_id, revision, expected_parent=None):
        if type(revision) is not int or revision < 0:
            abort(400, "Укажите номер редакции черновика.")
        row = db.execute(
            "SELECT revision, parent_id FROM drafts WHERE owner_id=?", (user_id,)
        ).fetchone()
        if revision != (row["revision"] if row else 0):
            abort(409, DRAFT_CONFLICT)
        # Черновик можно продолжить как самостоятельную проверку. Подменить
        # связанную редакцию другой без сохранения новой версии черновика нельзя.
        if expected_parent is not None and row and row["parent_id"] != expected_parent:
            abort(409, DRAFT_CONFLICT)

    @staticmethod
    def _save_draft(db, user_id, revision, parent_id=None, inputs=None):
        # Оставляем счётчик даже после удаления. Запоздалое автосохранение
        # из старой вкладки не должно восстановить уже отправленный договор.
        stamp = datetime.now(timezone.utc).isoformat() if inputs is not None else None
        raw = json.dumps(inputs, ensure_ascii=False, allow_nan=False) if inputs is not None else None
        db.execute("""
            INSERT INTO drafts(owner_id,revision,parent_id,inputs,updated_at) VALUES (?,?,?,?,?)
            ON CONFLICT(owner_id) DO UPDATE SET revision=excluded.revision, parent_id=excluded.parent_id,
                inputs=excluded.inputs, updated_at=excluded.updated_at
        """, (user_id, revision + 1, parent_id, raw, stamp))
        return dict(revision=revision + 1, parent_id=parent_id, inputs=inputs, updated_at=stamp)

    def put_draft(self, user_id, revision, parent_id=None, inputs=None):
        with self.connect(write=True) as db:
            if accounts.require_user(db)["id"] != user_id:
                abort(401)
            self._check_revision(db, user_id, revision)
            self._new_version(db, user_id, parent_id)
            return self._save_draft(db, user_id, revision, parent_id, inputs)

    def preflight(self, user_id, parent_id, draft_revision, draft_id=None):
        if parent_id is not None or draft_revision is not None:
            with self.connect() as db:
                self._new_version(db, user_id, parent_id)
                if draft_id is not None:
                    drafts.check(db,user_id,draft_id,draft_revision,parent_id)
                elif draft_revision is not None:
                    self._check_revision(db, user_id, draft_revision, parent_id)

    def insert(self, report, user_id, *, parent_id=None, draft_revision=None, draft_id=None, counterparty=""):
        with self.connect(write=True) as db:
            if user_id is None:
                if db.execute("SELECT 1 FROM users UNION ALL SELECT 1 FROM reports LIMIT 1").fetchone():
                    return
            elif accounts.require_user(db)["id"] != user_id:
                abort(401, "Учётная запись изменилась. Войдите заново.")
            # Между проверкой параметров и записью могла завершиться другая проверка.
            version = self._new_version(db, user_id, parent_id)
            if counterparty:
                from . import knowledge
                knowledge.attach(db, user_id, report, counterparty)
            if draft_id is not None:
                drafts.check(db,user_id,draft_id,draft_revision,parent_id,consume=True)
            elif draft_revision is not None:
                self._check_revision(db, user_id, draft_revision, parent_id)
                self._save_draft(db, user_id, draft_revision)
            db.execute("""
                INSERT INTO reports
                    (id, created_at, title, mode, decision, revision, count, reviewed, snapshot,
                     owner_id, parent_id, version)
                VALUES (:id, :created_at, :title, :mode, :decision, :revision,
                        :count, :reviewed, :snapshot, :owner, :parent, :version)
            """, {**self._values(report), "owner": user_id, "parent": parent_id, "version": version})
            if user_id is not None:
                action = "Создана проверка" if version == 1 else f"Повторная проверка, версия {version}"
                accounts.record(db, user_id, action, report["id"])

    def summaries(self, user_id):
        with self.connect() as db:
            if accounts.require_user(db)["id"] != user_id:
                abort(401)
            rows = db.execute("""
                SELECT r.id, r.title, r.created_at, r.decision, r.mode, r.count, r.reviewed,
                    r.owner_id, o.name owner_name, r.assignee_id, a.name assignee_name,
                    (SELECT status FROM approval_routes WHERE report_id=r.id) AS approval_status,
                    (SELECT s.due_on FROM approval_routes approval
                     JOIN approval_stages s ON s.route_id=approval.id AND s.status='active'
                     WHERE approval.status='active' AND approval.report_id=r.id) AS approval_due_on,
                """ + LINKS + REPORT_TABLES + " ORDER BY r.created_at DESC, r.rowid DESC",
                {"actor": user_id})
            today = date.today().isoformat()
            return [dict(row, approval_overdue=bool(row["approval_due_on"] and row["approval_due_on"] < today))
                    for row in rows]

    @staticmethod
    def _read(db, report_id, user_id):
        row = db.execute("""
            SELECT r.snapshot, r.owner_id, o.name owner_name, r.assignee_id, a.name assignee_name,
            """ + LINKS + REPORT_TABLES + " AND r.id=:report_id",
            {"actor": user_id, "report_id": report_id}).fetchone()
        if row is None:
            return None
        values = dict(row)
        snapshot = json.loads(values.pop("snapshot"))
        route = approval.describe(db, report_id)
        if route is not None:
            values["approval"] = route
        return {**snapshot, **values}

    def get(self, report_id, user_id):
        with self.connect() as db:
            if accounts.require_user(db)["id"] != user_id:
                abort(401)
            return self._read(db, report_id, user_id)

    def update(self, report, user_id, action):
        """Владелец делегирует право правки ровно одному проверяющему."""
        with self.connect(write=True) as db:
            if accounts.require_user(db)["id"] != user_id:
                abort(401, "Завершён сеанс работы.")
            cursor = db.execute("""
                UPDATE reports SET decision = :decision, reviewed = :reviewed,
                                   revision = :revision, snapshot = :snapshot
                WHERE id = :id AND revision = :revision - 1
                AND NOT EXISTS (SELECT 1 FROM reports WHERE parent_id=:id)
                AND NOT EXISTS (
                    SELECT 1 FROM approval_routes WHERE report_id=:id AND
                        ((status='active' AND :decision<>'pending') OR status IN ('approved','returned'))
                )
                AND ((owner_id = :actor AND assignee_id IS NULL)
                    OR (assignee_id = :actor AND decision = 'pending'))
            """, {**self._values(report), "actor": user_id})
            if not cursor.rowcount:
                return False
            accounts.record(db, user_id, action, report["id"])
            if report["assignee_id"] == user_id and report["decision"] != "pending":
                event = "returned" if report["decision"] == "return" else "forward"
                notifications.notify(db, report["owner_id"], report["id"], event)
            return True

    def assign(self, report_id, user_id, revision, target):
        with self.connect(write=True) as db:
            if accounts.require_user(db)["id"] != user_id:
                abort(401, "Завершён сеанс работы.")
            report = self._read(db, report_id, user_id)
            if not report:
                abort(404)
            if report["owner_id"] != user_id:
                abort(403, "Только владелец может передать проверку или отозвать доступ.")
            if report["next_id"]:
                abort(409, ARCHIVED)
            if type(revision) is not int or report["revision"] != revision:
                abort(409, "Проверка изменилась. Откройте свежую версию в истории.")
            if report.get("approval"):
                abort(409, "Согласование этой проверки управляется через маршрут.")
            if target is None:
                if not report["assignee_id"]:
                    abort(409, "У этой проверки нет согласующего.")
                action = "Отозван доступ к проверке"
            else:
                if report["decision"] != "pending" or report["assignee_id"]:
                    abort(409, "Для передачи нужна открытая проверка без согласующего.")
                _text(target, "Согласующий", 128)
                if target == user_id:
                    abort(400, "Выберите другого сотрудника.")
                member = db.execute("""
                    SELECT name FROM users WHERE id=? AND suspended=0 AND role IN ('approver','admin')
                """, (target,)).fetchone()
                if not member:
                    abort(400, "Согласующий недоступен. Обновите список.")
                action = "Проверка передана на согласование — " + member["name"]
            report["revision"] += 1
            db.execute("""
                UPDATE reports SET assignee_id=?, revision=?, snapshot=? WHERE id=?
            """, (target, report["revision"], self._values(report)["snapshot"], report_id))
            accounts.record(db, user_id, action, report_id)
            if target is not None:
                notifications.notify(db, target, report_id, "delegated")
            return self._read(db, report_id, user_id)

    def log_export(self, user_id, report_id, fmt):
        with self.connect(write=True) as db:
            if accounts.require_user(db)["id"] != user_id or not self._read(db, report_id, user_id):
                abort(404)
            accounts.record(db, user_id, "Скачан отчёт " + fmt.upper(), report_id)
