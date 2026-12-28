import json
import sqlite3
from sqlite3.dump import _iterdump
from review.database import connect as open_store
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from secrets import token_urlsafe
from threading import Barrier, Event

import pytest
from flask import request
from werkzeug.security import check_password_hash

from review import accounts, server


LOGIN = {"email": "first@example.test", "password": token_urlsafe(6)}
REGISTRATION = dict(LOGIN, name="Первый сотрудник")
SECOND = dict(REGISTRATION, email="second@example.test", name="Второй сотрудник")


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "reviews.sqlite3"


@pytest.fixture
def app(db_path, monkeypatch):
    monkeypatch.setattr(server.llm, "available", lambda: False)
    app = server.create_app(db_path)
    app.config["TESTING"] = True
    return app


def register(client, data=REGISTRATION):
    response = client.post("/api/auth/register", json=data)
    assert response.status_code == 201
    return response.json["user"]


def token(client):
    return client.get_cookie(accounts.COOKIE, path="/api").value


def test_demo_cookie_keeps_the_work_session(app, tmp_path):
    from run import DEMO_COOKIE

    demo = server.create_app(tmp_path / "demo.sqlite3")
    demo.config["SVERKA_SESSION_COOKIE"] = DEMO_COOKIE
    work_client = app.test_client()
    demo_client = demo.test_client()
    work_user = register(work_client)
    demo_client.set_cookie(accounts.COOKIE, token(work_client), path="/api")
    assert demo_client.get("/api/auth/session").json["user"] is None

    demo_user = register(demo_client, SECOND)
    demo_token = demo_client.get_cookie(DEMO_COOKIE, path="/api").value
    work_client.set_cookie(DEMO_COOKIE, demo_token, path="/api")
    assert demo_client.get("/api/auth/session").json["user"] == demo_user
    assert work_client.get("/api/auth/session").json["user"] == work_user

    assert demo_client.post("/api/auth/logout", json={}).status_code == 200
    assert demo_client.get_cookie(DEMO_COOKIE, path="/api") is None
    assert demo_client.get_cookie(accounts.COOKIE, path="/api").value == token(work_client)
    assert work_client.get("/api/auth/session").json["user"] == work_user


def test_anonymous_access_is_limited_to_public_endpoints(app):
    client = app.test_client()
    assert client.get("/api/status").status_code == 200
    assert client.get("/api/auth/session").json == {"first": True, "user": None}
    for path in ("reports", "reports/id/export/json", "examples", "users", "events", "approvers",
                 "evaluation", "disputa", "auth/session/extra"):
        response = client.get("/api/" + path)
        assert response.status_code == 401 and response.json["error"]
    for path in ("auth/logout", "auth/password", "reports", "import"):
        assert client.post("/api/" + path, json={}).status_code == 401
    assert client.patch("/api/auth/profile", json={}).status_code == 401
    assert client.post("/api/auth/register", json=REGISTRATION,
                       headers={"Origin": "https://example.test"}).status_code == 403
    assert client.get("/api/auth/session").json["first"]


@pytest.mark.parametrize("change", [
    {"name": "  Я "}, {"name": "Я" * 81}, {"name": "Ан\nна"}, {"name": []},
    {"email": "a..b@example.test"}, {"email": "a@-example.test"}, {"email": "a@localhost"},
    {"email": "a b@example.test"}, {"password": None}, {"password": "1234567"},
    {"password": "Я" * 129}, {"password": " " * 8}, {"password": "a" * 8 + "\ud800"},
    {"role": "admin"},
])
def test_invalid_account_cannot_claim_admin_role(app, change):
    client = app.test_client()
    response = client.post("/api/auth/register", data=json.dumps(dict(REGISTRATION, **change)),
                           content_type="application/json")
    assert response.status_code == 400 and response.json["error"]
    assert client.get("/api/auth/session").json == {"first": True, "user": None}


def test_session_and_credentials_survive_restart_and_expire_on_server(app, db_path, monkeypatch):
    now = int(accounts.time())
    monkeypatch.setattr(accounts, "time", lambda: now)
    client = app.test_client()
    response = client.post("/api/auth/register", json=dict(
        REGISTRATION, email=" First@EXAMPLE.test ", name="  Первый сотрудник "
    ))
    user = response.json["user"]
    assert user == {"id": user["id"], "name": REGISTRATION["name"], "email": LOGIN["email"],
                    "role": "admin", "season_enabled": True}
    cookie = response.headers["Set-Cookie"]
    assert all(part in cookie for part in ("HttpOnly", "SameSite=Strict", "Max-Age=43200"))
    assert response.headers["Cache-Control"] == "no-store"
    original = token(client)
    with closing(open_store(db_path)) as db:
        password_hash, = db.execute("SELECT password_hash FROM users").fetchone()
        assert password_hash.startswith("scrypt:") and check_password_hash(password_hash, LOGIN["password"])
        digest, expires_at = db.execute("SELECT digest, expires_at FROM sessions").fetchone()
        assert digest == sha256(original.encode()).hexdigest() and expires_at == now + 43200
        dump = "\n".join(_iterdump(db))
        assert original not in dump and LOGIN["password"] not in dump
    assert client.post("/api/auth/register", json=REGISTRATION).status_code == 409
    restarted = server.create_app(db_path).test_client()
    restarted.set_cookie(accounts.COOKIE, original, path="/api")
    assert restarted.get("/api/auth/session").json == {"first": False, "user": user}
    now += 43200
    assert restarted.get("/api/reports").status_code == 401
    assert restarted.get("/api/auth/session").json == {"first": False, "user": None}


@pytest.mark.parametrize("other", [SECOND, dict(SECOND, email="FIRST@EXAMPLE.TEST")])
def test_concurrent_first_signup_claims_legacy_reports_only_once(app, db_path, other):
    with closing(open_store(db_path)) as db, db:
        db.execute("""INSERT INTO reports
            (id, created_at, title, mode, decision, revision, count, reviewed, snapshot)
            VALUES ('legacy', '2026-01-01', 'Пример', 'rules', 'pending', 1, 0, 0, '{}')""")
    ready = Barrier(2)

    def signup(data):
        client = app.test_client()
        ready.wait(timeout=5)
        return client.post("/api/auth/register", json=data)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(signup, [REGISTRATION, other]))
    roles = [response.json["user"]["role"] for response in results if response.status_code == 201]
    if other == SECOND:
        assert sorted(roles) == ["admin", "employee"]
    else:
        assert roles == ["admin"] and sorted(r.status_code for r in results) == [201, 409]
    with closing(open_store(db_path)) as db:
        assert db.execute("SELECT owner_id FROM reports").fetchall() == db.execute(
            "SELECT id FROM users WHERE role = 'admin'"
        ).fetchall()
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] == len(roles)


def test_logout_revokes_cookie_and_login_limits_persist(app, db_path, monkeypatch):
    client = app.test_client()
    user = register(client)
    original = token(client)
    assert client.post("/api/auth/logout", json={}).json == {"ok": True}
    assert client.get_cookie(accounts.COOKIE, path="/api") is None
    client.set_cookie(accounts.COOKIE, original, path="/api")
    assert client.get("/api/events").status_code == 401
    unknown = client.post("/api/auth/login", json=dict(LOGIN, email=SECOND["email"]))
    assert unknown.status_code == 401
    for _ in range(accounts.ATTEMPTS):
        failed = client.post("/api/auth/login", json=dict(LOGIN, email=LOGIN["email"].upper(),
                                                          password="неверный"))
        assert failed.status_code == 401 and failed.json == unknown.json
    restarted = server.create_app(db_path).test_client()
    assert restarted.post("/api/auth/login", json=LOGIN).status_code == 429
    later = accounts.time() + accounts.WINDOW
    monkeypatch.setattr(accounts, "time", lambda: later)
    assert restarted.post("/api/auth/login", json=LOGIN).json == {"user": user}
    assert token(restarted) != original


def test_password_change_revokes_every_session_including_pending_login(app, monkeypatch):
    current, second, pending = (app.test_client() for _ in range(3))
    user = register(current)
    original = token(current)
    assert second.post("/api/auth/login", json=LOGIN).status_code == 200
    update = {"current_password": LOGIN["password"], "password": token_urlsafe(16)}
    assert current.post("/api/auth/password", json=dict(update, current_password="ошибка")).status_code == 400
    assert current.post("/api/auth/password", json=dict(update, password="123")).status_code == 400
    assert second.get("/api/reports").status_code == 200
    verified, resume = Event(), Event()

    def delayed_check(stored, password):
        result = check_password_hash(stored, password)
        if request.path == "/api/auth/login":
            verified.set()
            assert resume.wait(timeout=10)
        return result

    monkeypatch.setattr(accounts, "check_password_hash", delayed_check)
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(pending.post, "/api/auth/login", json=LOGIN)
        try:
            assert verified.wait(timeout=10)
            assert current.post("/api/auth/password", json=update).json == {"user": user}
        finally:
            resume.set()
        assert waiting.result().status_code == 401
    assert token(current) != original and current.get("/api/auth/session").json["user"] == user
    assert second.get("/api/events").status_code == 401
    pending.set_cookie(accounts.COOKIE, original, path="/api")
    assert pending.get("/api/events").status_code == 401
    assert second.post("/api/auth/login", json=LOGIN).status_code == 401
    assert second.post("/api/auth/login", json=dict(LOGIN, password=update["password"])).json == {"user": user}


def test_admin_roles_approvers_and_pending_assignments(app):
    admin, other = app.test_client(), app.test_client()
    first, second = register(admin), register(other, SECOND)
    # В справочнике сотрудников и при смене чужой роли личных настроек нет.
    assert first.pop("season_enabled") is True
    assert second.pop("season_enabled") is True
    url = "/api/users/" + second["id"]
    assert second["role"] == "employee"
    assert other.get("/api/users").status_code == 403
    assert other.patch(url, json={"role": "admin"}).status_code == 403
    assert admin.patch("/api/users/" + first["id"], json={"role": "employee"}).status_code == 403
    assert admin.patch("/api/users/missing", json={"role": "admin"}).status_code == 404
    assert admin.patch(url, json={"role": "owner"}).status_code == 400
    assert admin.get("/api/approvers").json == []
    assert other.get("/api/approvers").json == [{key: first[key] for key in ("id", "name")}]
    promoted = dict(second, role="approver")
    assert admin.patch(url, json={"role": "approver"}).json == {"user": promoted}
    assert other.get("/api/auth/session").json["user"] == dict(promoted, season_enabled=True)
    assert admin.get("/api/approvers").json == [{key: promoted[key] for key in ("id", "name")}]
    assert other.get("/api/users").status_code == 403
    assert sorted(admin.get("/api/users").json, key=lambda u: u["email"]) == [dict(first, suspended=False), dict(promoted, suspended=False)]
    inputs = admin.get("/api/examples").json[0]
    report = admin.post("/api/reports", json={"inputs": inputs, "mode": "rules"}).json
    assign = "/api/reports/" + report["id"] + "/assign"
    assigned = admin.post(assign, json={"revision": 1, "assignee_id": second["id"]})
    assert assigned.status_code == 200
    assert admin.patch(url, json={"role": "employee"}).status_code == 409
    assert admin.post(assign, json={"revision": 2, "assignee_id": None}).status_code == 200
    assert admin.patch(url, json={"role": "employee"}).json == {"user": second}


def test_two_admins_cannot_revoke_each_others_rights_simultaneously(app):
    first, second = app.test_client(), app.test_client()
    # Обе проверки сессии должны завершиться до начала транзакций смены роли.
    ready = Barrier(2)

    @app.before_request
    def synchronize():
        if request.method == "PATCH" and request.path.startswith("/api/users/"):
            ready.wait(timeout=10)

    one, two = register(first), register(second, SECOND)
    url_one, url_two = "/api/users/" + one["id"], "/api/users/" + two["id"]
    with app.extensions["reports"].connect(write=True) as db:
        db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (two["id"],))
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(first.patch, url_two, json={"role": "employee"})
        b = pool.submit(second.patch, url_one, json={"role": "employee"})
        assert sorted([a.result().status_code, b.result().status_code]) == [200, 403]
    assert sorted(c.get("/api/users").status_code for c in (first, second)) == [200, 403]


def test_profile_and_event_history_respect_scope_order_and_rollback(app, db_path):
    admin, other = app.test_client(), app.test_client()
    first, second = register(admin), register(other, SECOND)
    for data in ({"name": " "}, {"name": "Новое имя", "role": "admin"}):
        assert other.patch("/api/auth/profile", json=data).status_code == 400
    changed = other.patch("/api/auth/profile", json={"name": "  Новое имя  "})
    assert changed.json == {"user": dict(second, name="Новое имя")}
    events = other.get("/api/events").json
    assert [event["actor"] for event in events] == ["Новое имя", second["name"]]
    assert all(event["report_id"] is None for event in events)
    assert len(admin.get("/api/events").json) == 3
    with closing(open_store(db_path)) as db, db:
        for i in range(101):
            accounts.record(db, second["id"], f"Проверка {i}", str(i))
        accounts.record(db, first["id"], "Отдельное действие")
    with closing(open_store(db_path)) as db:
        accounts.record(db, second["id"], "Отмена")
        db.rollback()
    events = other.get("/api/events").json
    assert len(events) == 100
    assert [event["report_id"] for event in events] == [str(i) for i in range(100, 0, -1)]
    assert set(events[0]) == {"at", "actor", "action", "report_id"}
    assert datetime.fromisoformat(events[0]["at"]).tzinfo is not None
    all_events = admin.get("/api/events").json
    assert len(all_events) == 100 and all_events[0]["action"] == "Отдельное действие"


def test_stale_tab_cannot_modify_new_session(app):
    client = app.test_client()
    previous = register(client)
    client.post("/api/auth/logout", json={})
    current = register(client, SECOND)
    stale = {"X-Sverka-User": previous["id"]}
    assert client.get("/api/reports", headers=stale).status_code == 401
    assert client.patch("/api/auth/profile", json={"name": "Чужая вкладка"}, headers=stale).status_code == 401
    assert client.post("/api/auth/logout", json={}, headers=stale).status_code == 401
    assert client.get("/api/auth/session").json["user"] == current
    assert client.get("/api/reports", headers={"X-Sverka-User": current["id"]}).status_code == 200


def test_upgrade_from_database_without_accounts_preserves_reports(db_path):
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("""CREATE TABLE reports (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, title TEXT NOT NULL,
            mode TEXT NOT NULL, decision TEXT NOT NULL, revision INTEGER NOT NULL,
            count INTEGER NOT NULL, reviewed INTEGER NOT NULL, snapshot TEXT NOT NULL
        )""")
        db.execute("""INSERT INTO reports VALUES
            ('old', '2026-01-01', 'Пример', 'rules', 'pending', 3, 0, 0, '{"revision":3}')""")
    client = server.create_app(db_path).test_client()
    assert client.get("/api/reports").status_code == 401
    first = register(client)
    assert [r["id"] for r in client.get("/api/reports").json] == ["old"]
    other = server.create_app(db_path).test_client()
    assert register(other, SECOND)["role"] == "employee"
    assert other.get("/api/reports").json == []
    with closing(open_store(db_path)) as db:
        assert db.execute("SELECT owner_id, assignee_id, revision, snapshot FROM reports").fetchone() == (
            first["id"], None, 3, '{"revision":3}'
        )
