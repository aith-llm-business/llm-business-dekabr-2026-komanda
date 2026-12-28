"""Подтверждённое завершение остальных сеансов текущего пользователя."""
from secrets import token_urlsafe

import pytest
from werkzeug.security import check_password_hash

from review import accounts, server


URL = "/api/auth/logout-others"


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    app = server.create_app(tmp_path / "test.sqlite3")
    current, second, colleague = (app.test_client() for _ in range(3))
    # Основной сценарий должен быть доступен обычному сотруднику.
    account = {"name": "Администратор", "email": "one@example.test", "password": token_urlsafe(16)}
    assert colleague.post("/api/auth/register", json=account).status_code == 201
    credentials = {"email": "two@example.test", "password": token_urlsafe(16)}
    assert current.post("/api/auth/register", json=dict(credentials, name="Сотрудник")).status_code == 201
    assert second.post("/api/auth/login", json=credentials).status_code == 200
    return app, current, second, colleague, {"current_password": credentials["password"]}


def test_logout_others_revokes_only_own_sessions_and_rotates_cookie(sessions):
    app, current, second, colleague, body = sessions
    previous = current.get_cookie(accounts.COOKIE, path="/api").value
    user = current.get("/api/auth/session").json["user"]
    response = current.post(URL, json=body)
    assert response.status_code == 200 and response.json == {"user": user}
    assert "HttpOnly" in response.headers["Set-Cookie"]
    assert "SameSite=Strict" in response.headers["Set-Cookie"]
    assert current.get_cookie(accounts.COOKIE, path="/api").value != previous
    assert current.get("/api/reports").status_code == 200
    assert colleague.get("/api/reports").status_code == 200
    copy = app.test_client()
    copy.set_cookie(accounts.COOKIE, previous, path="/api")
    for session in (second, copy):
        assert session.get("/api/reports").status_code == 401
        assert session.post(URL, json=body).status_code == 401
    events = current.get("/api/events")
    assert events.json[0]["action"] == "Завершены другие сеансы"
    assert previous not in events.text and body["current_password"] not in events.text


def test_logout_others_requires_current_session_and_valid_confirmation(sessions):
    app, current, second, _, body = sessions
    assert app.test_client().post(URL, json=body).status_code == 401
    assert current.post(URL, json=body, headers={"Origin": "https://example.test"}).status_code == 403
    assert current.post(URL, json=body, headers={"X-Sverka-User": "other"}).status_code == 401
    for invalid in ({}, {"current_password": 123}, {"current_password": "x"*129},
                    dict(body, user_id="other"), {"current_password": "ошибка"}):
        assert current.post(URL, json=invalid).status_code == 400
    assert second.get("/api/reports").status_code == 200
    assert all(row["action"] != "Завершены другие сеансы" for row in current.get("/api/events").json)


def test_logout_others_shares_password_attempt_limit(sessions):
    _, current, second, _, body = sessions
    for _ in range(accounts.ATTEMPTS):
        assert current.post(URL, json={"current_password": "ошибка"}).status_code == 400
    assert current.post(URL, json=body).status_code == 429
    assert current.post("/api/auth/password", json=dict(body, password=token_urlsafe(16))).status_code == 429
    assert second.get("/api/reports").status_code == 200


def test_expiry_during_password_check_cannot_start_new_session(sessions, monkeypatch):
    _, current, _, _, body = sessions
    later = accounts.time() + accounts.SESSION_SECONDS + 1

    def check_and_expire(stored, password):
        result = check_password_hash(stored, password)
        monkeypatch.setattr(accounts, "time", lambda: later)
        return result

    monkeypatch.setattr(accounts, "check_password_hash", check_and_expire)
    response = current.post(URL, json=body)
    assert response.status_code == 401
    assert "Set-Cookie" not in response.headers
