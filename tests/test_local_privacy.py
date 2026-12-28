"""Проверка локальных ограничений. Только временные базы и заменённый адаптер."""
from secrets import token_urlsafe
from unittest.mock import Mock

import pytest

from review import disputa
from review.server import create_app


def register(client, email="one@example.test"):
    credentials = {"email": email, "password": token_urlsafe(16)}
    result = client.post("/api/auth/register", json=dict(credentials, name="Сотрудник"))
    assert result.status_code == 201
    return credentials


def test_closed_registration_preserves_existing_login(tmp_path):
    path = tmp_path / "test.sqlite3"
    account = register(create_app(path).test_client())
    client = create_app(path, closed_registration=True).test_client()
    assert client.get("/api/auth/session").json["registration_closed"] is True
    assert client.post("/api/auth/register", json=dict(account, name="Другой")).status_code == 403
    assert client.post("/api/auth/login", json=account).status_code == 200
    assert len(client.get("/api/users").json) == 1


@pytest.mark.parametrize("course", [False, True])
def test_external_mode_needs_explicit_server_permission_and_admin(tmp_path, monkeypatch, course):
    fake = Mock(side_effect=AssertionError("Внешние вызовы запрещены"))
    monkeypatch.setattr(disputa, "extract", fake)
    monkeypatch.setattr(disputa, "available", lambda: True)
    app = create_app(tmp_path / "test.sqlite3", allow_course=course)
    admin = app.test_client()
    register(admin)
    assert admin.get("/api/disputa").json["configured"] is course
    employee = app.test_client()
    register(employee, "two@example.test")
    assert not employee.get("/api/disputa").json["configured"]
    data = {"inputs": admin.get("/api/examples").json[0], "mode": "disputa",
            "model": disputa.MODELS[0], "consent": True}
    for client in ([employee] if course else [employee, admin]):
        assert client.post("/api/reports", json=data).status_code == 400
        assert client.get("/api/reports").json == []
    fake.assert_not_called()


def test_browser_boundaries(tmp_path):
    client = create_app(tmp_path / "test.sqlite3").test_client()
    register(client)
    path = "/api/auth/session"
    for extra in ({"Origin":"https://example.test"}, {"Sec-Fetch-Site":"same-site"},
                  {"Sec-Fetch-Site":"cross-site"}, {"Sec-Fetch-Mode":"navigate"}):
        assert client.get(path, headers=extra).status_code == 403
    response = client.get(path, headers={"Sec-Fetch-Site":"same-origin"})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "connect-src 'self'" in response.headers["Content-Security-Policy"]
    assert "camera=()" in response.headers["Permissions-Policy"]
    assert client.patch("/api/auth/profile", json={"name":"a" * 17000}).status_code == 413
