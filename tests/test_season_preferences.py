"""Праздничное оформление зависит от владельца сеанса и календаря."""

import sqlite3
from contextlib import closing
from hashlib import sha256
from secrets import token_urlsafe
from time import time

import pytest
from werkzeug.security import generate_password_hash

from review import accounts, server


URL = "/api/account/season"


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    return tmp_path / "reviews.sqlite3"


def register(client, email="profile@example.test"):
    login = {"email": email, "password": token_urlsafe(16)}
    response = client.post("/api/auth/register", json=dict(login, name="Сотрудник"))
    assert response.status_code == 201
    assert response.json["user"]["season_enabled"] is True
    return login, response.json["user"]


def test_toggle_persists_per_user_across_sessions_and_profile_updates(path):
    app = server.create_app(path)
    admin, other, parallel = (app.test_client() for _ in range(3))
    _, first = register(admin, "admin@example.test")
    login, second = register(other)
    assert parallel.post("/api/auth/login", json=login).json["user"] == second
    updated = dict(second, season_enabled=False)
    for _ in range(2):
        response = other.patch(URL, json={"enabled": False})
        assert response.status_code == 200 and response.json == {"user": updated}
        assert response.headers["Cache-Control"] == "no-store"
    assert parallel.get("/api/auth/session").json["user"] == updated
    assert admin.get("/api/auth/session").json["user"] == first
    assert all("season_enabled" not in row for row in admin.get("/api/users").json)
    updated["name"] = "Новое имя"
    assert other.patch("/api/auth/profile", json={"name": updated["name"]}).json["user"] == updated
    new_password = token_urlsafe(16)
    change = {"current_password": login["password"], "password": new_password}
    assert other.post("/api/auth/password", json=change).json["user"] == updated
    assert parallel.patch(URL, json={"enabled": True}).status_code == 401
    assert other.post("/api/auth/logout", json={}).status_code == 200
    restarted = server.create_app(path).test_client()
    login["password"] = new_password
    assert restarted.post("/api/auth/login", json=login).json["user"] == updated
    assert restarted.patch(URL, json={"enabled": True}).json["user"]["season_enabled"] is True
    assert restarted.get("/api/auth/session").json["user"]["season_enabled"] is True


def test_toggle_accepts_only_boolean_for_current_user(path):
    client = server.create_app(path).test_client()
    assert client.patch(URL, json={"enabled": False}).status_code == 401
    _, user = register(client)
    for payload in [
        {}, [], True, {"enabled": False, "id": user["id"]}, {"season": "winter"},
        {"enabled": False, "holiday": "winter"}, {"enabled": "off"}, {"enabled": 0},
        {"enabled": 1}, {"enabled": None}, {"enabled": []}, {"enabled": {}},
    ]:
        assert client.patch(URL, json=payload).status_code == 400
    for headers, status in [
        ({"X-Sverka-User": "other"}, 401), ({"Origin": "https://example.test"}, 403),
    ]:
        assert client.patch(URL, json={"enabled": False}, headers=headers).status_code == status
    assert client.get("/api/auth/session").json["user"] == user


def test_upgrade_enables_existing_user_and_preserves_live_session(path):
    token = token_urlsafe(32)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE users (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL, password_hash TEXT NOT NULL
            );
            CREATE TABLE sessions (
                digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                expires_at INTEGER NOT NULL
            );
        """)
        db.execute("INSERT INTO users VALUES ('u', 'Сотрудник', 'old@example.test', 'employee', ?)",
                   (generate_password_hash(token_urlsafe(16), method="scrypt"),))
        db.execute("INSERT INTO sessions VALUES (?, 'u', ?)",
                   (sha256(token.encode()).hexdigest(), int(time()) + 3600))
    for expected in [True, False]:
        client = server.create_app(path).test_client()
        client.set_cookie(accounts.COOKIE, token, path="/api")
        user = client.get("/api/auth/session").json["user"]
        assert user["id"] == "u" and user["season_enabled"] is expected
        assert client.patch(URL, json={"enabled": False}).status_code == 200
