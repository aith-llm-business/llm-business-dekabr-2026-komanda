"""Ограничение доступа без потери материалов сотрудника."""

from secrets import token_urlsafe
from review.server import create_app


def test_suspend_revoke_resume(tmp_path):
    path = tmp_path / "staff.sqlite3"
    app = create_app(path)
    admin, other, parallel = [app.test_client() for _ in range(3)]
    password = token_urlsafe(16)
    credentials = {"email": "second@example.test", "password": token_urlsafe(16)}
    first = admin.post("/api/auth/register", json={
        "name":"Руководитель", "email":"first@example.test", "password":password
    }).json["user"]
    second = other.post("/api/auth/register", json=dict(credentials, name="Сотрудник")).json["user"]
    assert parallel.post("/api/auth/login", json=credentials).status_code == 200
    sample = other.get("/api/examples").json[0]
    own = other.post("/api/reports", json={"inputs":sample, "mode":"rules"}).json
    path_user = "/api/users/" + second["id"]
    access = path_user + "/access"
    data = {"current_password":password, "suspended":True}
    assert admin.patch(path_user, json={"role":"approver"}).status_code == 200
    assert admin.get("/api/approvers").json[0]["id"] == second["id"]
    assert other.patch("/api/users/"+first["id"]+"/access", json=data).status_code == 403
    assert admin.patch("/api/users/"+first["id"]+"/access", json=data).status_code == 403
    assert admin.patch(access, json=dict(data, suspended=1)).status_code == 400
    assert admin.patch(access, json=dict(data, current_password="wrong")).status_code == 400
    assert other.get("/api/reports").status_code == 200
    assert admin.patch(access, json=data).json["user"]["suspended"] is True
    assert admin.get("/api/approvers").json == []
    for user in [other, parallel]:
        assert user.get("/api/reports").status_code == 401
    assert create_app(path).test_client().post("/api/auth/login", json=credentials).status_code == 401
    assert admin.patch(access, json=dict(data, suspended=False)).json["user"]["suspended"] is False
    assert other.get("/api/reports").status_code == 401
    assert other.post("/api/auth/login", json=credentials).status_code == 200
    assert other.get("/api/reports").json[0]["id"] == own["id"]
    assert parallel.get("/api/reports").status_code == 401
    events = [r["action"] for r in admin.get("/api/events").json]
    assert any("Доступ закрыт" in item for item in events)
    assert any("Доступ восстановлен" in item for item in events)
    assert not any(password in item for item in events)
