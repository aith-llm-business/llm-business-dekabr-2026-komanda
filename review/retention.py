"""Сроки хранения и подтверждаемая очистка данных владельца."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from secrets import token_urlsafe

from flask import abort, jsonify, request
from itsdangerous import BadData, URLSafeTimedSerializer

from . import accounts
from .validation import _object

MIN_DAYS = 1
MAX_DAYS = 3650
MAX_SELECTION = 100
PREVIEW_SECONDS = 300
STALE = "Состав выбранных данных изменился. Обновите список и подтвердите удаление заново."


def _policy(db, owner):
    row = db.execute("""
        SELECT report_days, draft_days, revision FROM retention_settings WHERE owner_id=?
    """, (owner,)).fetchone()
    return dict(row) if row else dict(report_days=None, draft_days=None, revision=0)


def _deadline(stamp, days, now):
    if days is None:
        return dict(due=False, due_at=None)
    try:
        updated = datetime.fromisoformat(stamp)
        if updated.tzinfo is None:
            return dict(due=False, due_at=None)
        deadline = updated + timedelta(days=days)
    except (ValueError, TypeError, OverflowError):
        return dict(due=False, due_at=None)
    return dict(due=now >= deadline, due_at=deadline.isoformat())


def _drafts(db, owner, days, now):
    rows = [dict(row) for row in db.execute("""
        SELECT id, title, revision, parent_id, updated_at FROM named_drafts WHERE owner_id=?
    """, (owner,))]
    old = db.execute("""
        SELECT revision, parent_id, updated_at, inputs FROM drafts
        WHERE owner_id=? AND inputs IS NOT NULL
    """, (owner,)).fetchone()
    if old:
        title = json.loads(old["inputs"]).get("title") or "Черновик проверки"
        rows.append(dict(id="legacy", title=title, revision=old["revision"],
                         parent_id=old["parent_id"], updated_at=old["updated_at"]))
    rows.sort(key=lambda row: (row["updated_at"] or "", row["id"]), reverse=True)
    return {
        row["id"]: dict(row, **_deadline(row["updated_at"], days, now))
        for row in rows
    }


def _reports(db, owner, days, drafts, now):
    rows = [dict(row) for row in db.execute("""
        SELECT r.id, r.title, r.created_at, r.parent_id, r.revision, r.decision, r.assignee_id,
               MAX(e.id) AS last_event_id, MAX(e.at) AS last_event_at, COUNT(e.id) AS event_count
        FROM reports r LEFT JOIN events e ON e.report_id=r.id
        WHERE r.owner_id=? GROUP BY r.id
    """, (owner,))]
    children = {row["parent_id"]: row for row in rows if row["parent_id"] is not None}
    linked = defaultdict(list)
    for draft in drafts.values():
        linked[draft["parent_id"]].append(draft["id"])

    # Штатные маршруты никогда не создают связь между разными владельцами.
    # Защитная проверка нужна для старых и восстановленных баз.
    foreign_links = {row[0] for row in db.execute("""
        SELECT r.parent_id FROM reports r JOIN reports p ON p.id=r.parent_id
        WHERE p.owner_id=:owner AND r.owner_id IS NOT :owner
        UNION
        SELECT d.parent_id FROM named_drafts d JOIN reports p ON p.id=d.parent_id
        WHERE p.owner_id=:owner AND d.owner_id<>:owner
        UNION
        SELECT d.parent_id FROM drafts d JOIN reports p ON p.id=d.parent_id
        WHERE p.owner_id=:owner AND (d.owner_id<>:owner OR d.inputs IS NULL)
    """, {"owner": owner})}

    result = []
    for row in rows:
        if row["parent_id"] is not None:
            continue
        chain = [row]
        while chain[-1]["id"] in children:
            chain.append(children[chain[-1]["id"]])
        latest = chain[-1]
        updated = max(max(version["created_at"], version["last_event_at"] or "") for version in chain)
        blocked = None
        if any(version["assignee_id"] is not None for version in chain):
            blocked = "Сначала отзовите назначение согласующего."
        elif any(version["id"] in foreign_links for version in chain):
            blocked = "Невозможно удалить договор со связанной записью другого владельца или нарушенной связью."
        linked_drafts = [
            draft_id for version in chain for draft_id in linked[version["id"]]
        ]
        limit = None if latest["decision"] == "pending" else days
        entry = dict(
            id=row["id"], latest_id=latest["id"], title=latest["title"], updated_at=updated,
            versions=len(chain), blocked=blocked, linked_drafts=linked_drafts,
            **_deadline(updated, limit, now),
        )
        result.append((entry, chain))
    result.sort(key=lambda item: (item[0]["updated_at"], item[0]["id"]), reverse=True)
    return {entry["id"]: (entry, chain) for entry, chain in result}


def _selection(payload):
    selected = _object(payload, {"reports", "drafts"})
    ids = []
    for group in selected.values():
        if not isinstance(group, list) or len(group) > MAX_SELECTION:
            abort(400, "Выберите до 100 договоров и черновиков за один раз.")
        if any(not isinstance(value, str) or not 1 <= len(value) <= 128 for value in group):
            abort(400, "Выберите записи для удаления из списка.")
        if len(set(group)) != len(group):
            abort(400, "Записи для удаления не должны повторяться.")
        ids.extend(group)
    if not 1 <= len(ids) <= MAX_SELECTION:
        abort(400, "Выберите от одной до 100 записей.")
    return selected


def _chosen(db, owner, selection, *, confirmed=False):
    now = datetime.now(timezone.utc)
    draft_list = _drafts(db, owner, None, now)
    report_list = _reports(db, owner, None, draft_list, now) if selection["reports"] else {}
    chains = []
    draft_ids = set(selection["drafts"])
    if draft_ids - draft_list.keys() or set(selection["reports"]) - report_list.keys():
        abort(409 if confirmed else 404, STALE if confirmed else "Выбранная запись недоступна.")
    for report_id in selection["reports"]:
        report, chain = report_list[report_id]
        if report["blocked"]:
            abort(409, report["blocked"])
        if set(report["linked_drafts"]) - draft_ids:
            abort(409, "Выберите связанные черновики вместе с договором или сохраните их отдельно.")
        chains.append(chain)
    chosen = [draft_list[item] for item in selection["drafts"]]
    return chains, chosen


def _summary(chains, drafts):
    return dict(report_count=len(chains), version_count=sum(map(len, chains)),
                draft_count=len(drafts),
                event_count=sum(row["event_count"] for chain in chains for row in chain))


def _fingerprint(chains, drafts):
    # Не включаем тексты в подтверждение. Снимки, решения, права и черновики
    # проверяем повторно по редакциям и метаданным внутри транзакции удаления.
    reports = [
        [row["id"], row["parent_id"], row["revision"], row["last_event_id"], row["event_count"],
         row["assignee_id"]]
        for chain in chains for row in chain
    ]
    linked = [[row["id"], row["revision"], row["parent_id"], row["updated_at"]] for row in drafts]
    return sha256(json.dumps([reports, linked], separators=(",", ":")).encode()).hexdigest()


def install(app, store):
    with store.connect(write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS retention_settings (
                owner_id TEXT PRIMARY KEY REFERENCES users(id),
                report_days INTEGER, draft_days INTEGER, revision INTEGER NOT NULL
            )
        """)

    secret = token_urlsafe(32)

    def session_signer():
        return URLSafeTimedSerializer(secret, salt="sverka-retention:" + accounts._cookie_digest())

    @app.get("/api/retention")
    def list_retention():
        with store.connect() as db:
            owner = accounts.require_user(db)["id"]
            settings = _policy(db, owner)
            now = datetime.now(timezone.utc)
            drafts = _drafts(db, owner, settings["draft_days"], now)
            reports = _reports(db, owner, settings["report_days"], drafts, now)
            return jsonify(
                **settings, limits=dict(min=MIN_DAYS, max=MAX_DAYS, selection=MAX_SELECTION),
                reports=[entry for entry, _ in reports.values()],
                drafts=[{key: row[key] for key in ("id", "title", "updated_at", "due", "due_at")}
                        for row in drafts.values()],
            )

    @app.put("/api/retention")
    def update_retention():
        body = _object(request.get_json(), {"revision", "report_days", "draft_days"})
        for key in ("report_days", "draft_days"):
            days = body[key]
            if days is not None and (type(days) is not int or not MIN_DAYS <= days <= MAX_DAYS):
                abort(400, f"Укажите срок от {MIN_DAYS} до {MAX_DAYS} дней или снимите ограничение.")
        if type(body["revision"]) is not int:
            abort(400, "Укажите номер редакции настроек.")
        with store.connect(write=True) as db:
            owner = accounts.require_user(db)["id"]
            if body["revision"] != _policy(db, owner)["revision"]:
                abort(409, "Сроки хранения изменились. Обновите настройки.")
            db.execute("""
                INSERT INTO retention_settings (owner_id, report_days, draft_days, revision)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET report_days=excluded.report_days,
                    draft_days=excluded.draft_days, revision=excluded.revision
            """, (owner, body["report_days"], body["draft_days"], body["revision"] + 1))
            accounts.record(db, owner, "Изменены сроки хранения")
            return jsonify(_policy(db, owner))

    @app.post("/api/retention/preview")
    def preview_retention():
        selection = _selection(request.get_json())
        with store.connect() as db:
            owner = accounts.require_user(db)["id"]
            chains, drafts = _chosen(db, owner, selection)
            token = session_signer().dumps({
                "owner": owner, "selection": selection,
                "fingerprint": _fingerprint(chains, drafts),
            })
            return jsonify(**_summary(chains, drafts), token=token)

    @app.post("/api/retention/delete")
    def delete_retention():
        token = _object(request.get_json(), {"token"})["token"]
        if not isinstance(token, str) or not 1 <= len(token) <= 32_000:
            abort(400, "Сначала откройте подтверждение удаления.")
        with store.connect(write=True) as db:
            owner = accounts.require_user(db)["id"]
            try:
                preview = session_signer().loads(token, max_age=PREVIEW_SECONDS)
            except BadData:
                abort(409, "Подтверждение устарело. Откройте его заново в текущем сеансе.")
            if preview["owner"] != owner:
                abort(409, "Откройте подтверждение удаления в текущем сеансе.")
            chains, drafts = _chosen(db, owner, preview["selection"], confirmed=True)
            if _fingerprint(chains, drafts) != preview["fingerprint"]:
                abort(409, STALE)
            summary = _summary(chains, drafts)
            db.execute("PRAGMA secure_delete=ON")
            for draft in drafts:
                if draft["id"] == "legacy":
                    store._save_draft(db, owner, draft["revision"])
                else:
                    db.execute("DELETE FROM named_drafts WHERE owner_id=? AND id=?", (owner, draft["id"]))
            for chain in chains:
                for row in reversed(chain):
                    db.execute("DELETE FROM events WHERE report_id=?", (row["id"],))
                    db.execute("DELETE FROM reports WHERE owner_id=? AND id=?", (owner, row["id"]))
            accounts.record(db, owner, "Очистка данных: "
                            f"версий договоров {summary['version_count']}, черновиков {summary['draft_count']}, "
                            f"событий {summary['event_count']}")
            return jsonify(**summary)
