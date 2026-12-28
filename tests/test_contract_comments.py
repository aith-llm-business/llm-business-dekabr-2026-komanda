"""Права, версия и привязка обсуждений проверяются на временной базе."""

import copy

import pytest

from review import server


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    app = server.create_app(tmp_path / "comments.sqlite3")
    clients = [app.test_client() for _ in range(3)]
    users = []
    for name, client in zip(("Владелец", "Согласующий", "Коллега"), clients):
        response = client.post("/api/auth/register", json={
            "name": name, "email": f"account{len(users)}@example.test", "password": "Synthetic-test-418",
        })
        assert response.status_code == 201
        users.append(response.json["user"])
    owner, reviewer, outsider = clients
    response = owner.patch(f"/api/users/{users[1]['id']}", json={"role": "approver"})
    assert response.status_code == 200
    sample = copy.deepcopy(owner.get("/api/examples").json[0])
    sample["contract"] = "Договор оказания услуг\r\n\r\n1. Консультационные услуги.\r\n2. Оплата после подписания акта."
    response = owner.post("/api/reports", json={"inputs": sample, "mode": "rules"})
    assert response.status_code == 201
    return app, owner, reviewer, outsider, users[1]["id"], response.json


def _url(report):
    return f"/api/reports/{report['id']}/comments"


def _assign(owner, report, user_id):
    response = owner.post(f"/api/reports/{report['id']}/assign", json={
        "revision": report["revision"], "assignee_id": user_id,
    })
    assert response.status_code == 200
    return response.json


def test_comment_access_follows_current_assignment(workspace):
    app, owner, reviewer, outsider, reviewer_id, report = workspace
    url = _url(report)
    assert app.test_client().get(url).status_code == 401
    assert reviewer.get(url).status_code == 404
    assert outsider.post(url, json={"line": 2, "text": "Вопрос"}).status_code == 404
    shared = _assign(owner, report, reviewer_id)
    response = reviewer.post(url, json={"line": 2, "text": "Уточнить состав услуг."})
    assert response.status_code == 201
    thread, = response.json["threads"]
    assert thread["line"] == 2
    assert thread["can_resolve"]
    assert thread["posts"][0]["name"] == "Согласующий"
    assert outsider.get(url).status_code == 404

    response = owner.post(url, json={"thread_id": thread["id"], "text": "Перечень в приложении."})
    assert response.status_code == 201
    assert [row["text"] for row in response.json["threads"][0]["posts"]] == [
        "Уточнить состав услуг.", "Перечень в приложении.",
    ]
    revoked = _assign(owner, shared, None)
    assert revoked["revision"] == shared["revision"] + 1
    assert reviewer.get(url).status_code == 404
    assert reviewer.post(url, json={"thread_id": thread["id"], "text": "Уточнение"}).status_code == 404
    assert reviewer.patch(url+"/"+thread["id"], json={"resolved": True, "revision": 2}).status_code == 404
    assert len(owner.get(url).json["threads"][0]["posts"]) == 2


def test_paragraph_and_thread_revisions_are_validated(workspace):
    _, owner, reviewer, _, reviewer_id, report = workspace
    url = _url(report)
    for line in (True, -1, 1, 4):
        assert owner.post(url, json={"line": line, "text": "Заметка"}).status_code == 400
    assert owner.post(url, json={"line": 2, "text": "x" * 2001}).status_code == 400
    first = owner.post(url, json={"line": 2, "text": "Проверить срок."})
    assert first.status_code == 201
    thread, = first.json["threads"]
    path = url+"/"+thread["id"]
    assert owner.post(url, json={"line": 2, "text": "Ещё комментарий"}).status_code == 409
    _assign(owner, report, reviewer_id)
    assert reviewer.patch(path, json={"resolved": True, "revision": thread["revision"]}).status_code == 403
    reply = reviewer.post(url, json={"thread_id": thread["id"], "text": "Уточняю."})
    assert reply.status_code == 201
    assert owner.patch(path, json={"resolved": True, "revision": thread["revision"]}).status_code == 409
    revision = reply.json["threads"][0]["revision"]
    done = owner.patch(path, json={"resolved": True, "revision": revision})
    assert done.status_code == 200 and done.json["threads"][0]["resolved"]
    assert reviewer.post(url, json={"thread_id": thread["id"], "text": "Проверено"}).status_code == 409
    reopened = owner.patch(path, json={"resolved": False, "revision": revision + 1})
    assert reopened.status_code == 200 and not reopened.json["threads"][0]["resolved"]


def test_archived_comments_stay_with_exact_version_and_are_removed_in_cleanup(workspace):
    app, owner, _, _, _, report = workspace
    url = _url(report)
    old = owner.post(url, json={"line": 2, "text": "Обсуждение первой редакции."})
    assert old.status_code == 201
    thread, = old.json["threads"]
    later = owner.post("/api/reports", json={"inputs": report["inputs"], "mode": "rules", "parent_id": report["id"]})
    assert later.status_code == 201
    new_url = _url(later.json)
    assert owner.get(new_url).json["threads"] == []
    assert owner.post(new_url, json={"thread_id": thread["id"], "text": "Перенос"}).status_code == 404
    assert not owner.get(url).json["can_write"]
    assert not owner.get(url).json["threads"][0]["can_resolve"]
    assert owner.post(url, json={"line": 3, "text": "Ещё комментарий"}).status_code == 409
    assert owner.patch(url+"/"+thread["id"], json={"resolved": True, "revision": thread["revision"]}).status_code == 409
    preview = owner.post("/api/retention/preview", json={"reports": [report["id"]], "drafts": []})
    assert preview.status_code == 200
    result = owner.post("/api/retention/delete", json={"token": preview.json["token"]})
    assert result.status_code == 200
    with app.extensions["reports"].connect() as db:
        assert db.execute("SELECT COUNT(*) FROM contract_comment_threads").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM contract_comment_posts").fetchone()[0] == 0
