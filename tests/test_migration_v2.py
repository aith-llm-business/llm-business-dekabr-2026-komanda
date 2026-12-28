"""Обновление базы существующих пользователей до «Сверки» 2.0."""
from contextlib import closing
from hashlib import sha256
import json
from secrets import token_urlsafe
import sqlite3
from review.database import connect as open_store
from time import time

import pytest
from werkzeug.security import generate_password_hash

from review.server import create_app


# Схема до появления версий, библиотеки и черновиков. Не создаём её кодом
# приложения, иначе тест с самого начала получит уже обновлённую базу.
OLD_SCHEMA = """
    PRAGMA foreign_keys = ON;
    CREATE TABLE users (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
        role TEXT NOT NULL CHECK(role IN ('admin', 'employee', 'approver')),
        password_hash TEXT NOT NULL
    );
    CREATE TABLE sessions (
        digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
        expires_at INTEGER NOT NULL
    );
    CREATE TABLE login_attempts (email_digest TEXT NOT NULL, at INTEGER NOT NULL);
    CREATE TABLE events (
        id INTEGER PRIMARY KEY, at TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id),
        actor TEXT NOT NULL, action TEXT NOT NULL, report_id TEXT
    );
    CREATE INDEX personal_events ON events(user_id, id DESC);
    CREATE TABLE reports (
        id TEXT PRIMARY KEY, created_at TEXT NOT NULL, title TEXT NOT NULL,
        mode TEXT NOT NULL, decision TEXT NOT NULL, revision INTEGER NOT NULL,
        count INTEGER NOT NULL, reviewed INTEGER NOT NULL, snapshot TEXT NOT NULL,
        owner_id TEXT REFERENCES users(id), assignee_id TEXT REFERENCES users(id)
    );
    CREATE INDEX ix_owner_id ON reports(owner_id, created_at DESC);
    CREATE INDEX ix_assignee_id ON reports(assignee_id, created_at DESC);
"""
USERS = [
    ("manager", "Администратор", "manager@example.test", "admin"),
    ("owner", "Сотрудник", "owner@example.test", "employee"),
    ("reviewer", "Согласующий", "reviewer@example.test", "approver"),
]
INPUTS = {
    "title": "Договор оказания услуг № 17",
    "contract": "1.1. Срок оплаты услуг составляет 15 календарных дней после подписания акта.",
    "template": "1.1. Оплата производится после подписания акта.",
    "policy": "1.1. Сверьте срок оплаты с параметрами сделки.",
    "deal": {"amount": 50000, "payment_days": 30, "acceptance_days": 5},
}
FINDING = {
    "code": "payment", "severity": "high", "title": "Срок оплаты отличается",
    "quote": INPUTS["contract"], "location": "п. 1.1", "source": "Параметры сделки",
    "source_quote": "30", "reason": "В проекте 15 дней, по сделке 30 дней.",
    "suggestion": "Изменить срок оплаты.", "status": "accepted",
    "note": "Срок уточнён", "edited_suggestion": "Установить срок оплаты в 30 календарных дней.",
}
PRIVATE = {
    "id": "private", "created_at": "2026-10-01T10:00:00+00:00", "title": INPUTS["title"],
    "mode": "rules", "inputs": INPUTS, "findings": [FINDING], "revision": 4,
    "decision": "return", "comment": "Исправить срок", "warning": "", "hints": {}, "duration_ms": 8,
}
# Одинаковое название у двух независимых проверок не делает их версиями одного договора.
ASSIGNED = {
    **PRIVATE, "id": "assigned", "created_at": "2026-10-02T10:00:00+00:00",
    "decision": "pending", "comment": "", "revision": 2,
    "findings": [dict(FINDING, status="pending", note="", edited_suggestion="")],
}
EVENT = {
    "at": "2026-10-02T10:05:00+00:00", "actor": "Сотрудник",
    "action": "Проверка передана на согласование — Согласующий",
}


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    path = tmp_path / "before-v2.sqlite3"
    password = token_urlsafe(15)
    tokens = {user[0]: token_urlsafe(32) for user in USERS}
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(OLD_SCHEMA)
        for user in USERS:
            secret = password if user[0] == "owner" else token_urlsafe(15)
            db.execute("INSERT INTO users VALUES (?,?,?,?,?)",
                       (*user, generate_password_hash(secret, method="scrypt")))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                       (sha256(tokens[user[0]].encode()).hexdigest(), user[0], int(time()) + 3600))
        for report, target, reviewed in [(PRIVATE, None, 1), (ASSIGNED, "reviewer", 0)]:
            db.execute("""
                INSERT INTO reports VALUES (
                    :id, :created_at, :title, :mode, :decision, :revision,
                    1, :reviewed, :snapshot, 'owner', :target
                )
            """, {**report, "reviewed": reviewed, "snapshot": json.dumps(report, ensure_ascii=False),
                  "target": target})
        db.execute("INSERT INTO events VALUES (17,:at,'owner',:actor,:action,'assigned')", EVENT)
    return path, password, tokens


def session(app, tokens, user_id):
    client = app.test_client()
    client.set_cookie("sverka_session", tokens[user_id], path="/api")
    assert client.get("/api/auth/session").json["user"]["id"] == user_id
    return client


def test_migration_preserves_accounts_permissions_and_history(legacy):
    path, password, tokens = legacy
    app = create_app(path)
    owner = session(app, tokens, "owner")
    approver = session(app, tokens, "reviewer")
    admin = session(app, tokens, "manager")

    assert sorted((u["id"], u["name"], u["email"], u["role"])
                  for u in admin.get("/api/users").json) == sorted(USERS)
    for member in [owner, approver]:
        assert member.get("/api/users").status_code == 403
    login = app.test_client().post("/api/auth/login", json={
        "email": "owner@example.test", "password": password,
    })
    assert login.status_code == 200 and login.json["user"]["id"] == "owner"

    history = owner.get("/api/reports").json
    assert [(r["id"], r["count"], r["reviewed"]) for r in history] == [
        ("assigned", 1, 0), ("private", 1, 1)
    ]
    assert approver.get("/api/reports").json == history[:1]
    assert admin.get("/api/reports").json == []
    for expected in [PRIVATE, ASSIGNED]:
        url = "/api/reports/" + expected["id"]
        report = owner.get(url).json
        assert {k: report[k] for k in expected} == expected
        assert report["owner_id"] == "owner"
        assert report["version"] == 1
        assert report["parent_id"] is None and report["next_id"] is None
        assert admin.get(url).status_code == 404
        assert admin.get(url + "/activity").status_code == 404

    assert approver.get("/api/reports/private").status_code == 404
    url = "/api/reports/assigned"
    assert approver.get(url).json["assignee_id"] == "reviewer"
    for member in [owner, approver]:
        assert member.get(url + "/activity").json == [EVENT]
    assert admin.patch("/api/users/reviewer", json={"role": "employee"}).status_code == 409
    decision = {
        "revision": ASSIGNED["revision"], "decision": "return", "comment": "Вернуть",
        "findings": [{k: FINDING[k] for k in ("code", "status", "note", "edited_suggestion")}],
    }
    assert owner.patch(url, json=decision).status_code == 403
    assert approver.patch(url, json=decision).status_code == 200
    assert owner.get(url).json["decision"] == "return"


def test_reinitialization_keeps_old_snapshots_and_new_workspace(legacy):
    path, _, tokens = legacy
    owner = session(create_app(path), tokens, "owner")
    assert owner.get("/api/library").json == []
    assert owner.get("/api/draft").json["revision"] == 0
    template = {"kind": "template", "title": "Условия оплаты", "text": INPUTS["template"]}
    saved = owner.post("/api/library", json=template)
    assert saved.status_code == 201
    data = dict(INPUTS, contract=INPUTS["contract"].replace("15", "30"))
    payload = {"mode": "rules", "parent_id": "private", "inputs": data}
    created = owner.post("/api/reports", json=payload)
    assert created.status_code == 201
    child = created.json
    assert child["version"] == 2 and child["parent_id"] == "private"
    draft = owner.put("/api/draft", json={"revision": 0, "inputs": data, "parent_id": child["id"]})
    assert draft.status_code == 200
    events = owner.get("/api/events").json

    app = create_app(path)
    owner = session(app, tokens, "owner")
    assert owner.get("/api/draft").json == draft.json
    assert owner.get("/api/library").json == [saved.json]
    assert owner.get("/api/events").json == events
    assert len(owner.get("/api/reports").json) == 3
    assert owner.get("/api/reports/private").json["next_id"] == child["id"]
    assert owner.post("/api/reports", json=payload).status_code == 409
    url = "/api/reports/" + child["id"]
    assert owner.get(url).json == child
    comparison = owner.get(url + "/comparison").json
    assert comparison["previous_inputs"] == INPUTS
    assert comparison["resolved"] == [FINDING]
    reviewer = session(app, tokens, "reviewer")
    assert [r["id"] for r in reviewer.get("/api/reports").json] == ["assigned"]
    assert reviewer.get(url + "/comparison").status_code == 404
    assert reviewer.get("/api/reports/assigned/activity").json == [EVENT]
    with closing(open_store(path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        for original in [ASSIGNED, PRIVATE]:
            row = db.execute("SELECT snapshot, version, parent_id FROM reports WHERE id=?",
                             (original["id"],)).fetchone()
            assert row == (json.dumps(original, ensure_ascii=False), 1, None)
