"""Несколько редакторов на независимом зашифрованном хранилище."""

from secrets import token_urlsafe

import pytest

from review import accounts, server


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    instance = server.create_app(tmp_path / "draft-workspace.sqlite3")
    instance.config["TESTING"] = True
    return instance


def _actor(app, name):
    client = app.test_client()
    result = client.post("/api/auth/register", json={
        "name": name, "email": f"{name}@example.test", "password": token_urlsafe(15),
    })
    assert result.status_code == 201
    return client


@pytest.fixture
def client(app):
    return _actor(app, "writer")


@pytest.fixture
def data(client):
    return client.get("/api/examples").json[0]


def create(client, data, parent_id=None):
    response = client.post("/api/drafts", json={"inputs": data, "parent_id": parent_id})
    assert response.status_code == 201, response.json
    return response.json


def payload(draft):
    return dict(inputs=draft["inputs"], revision=draft["revision"], parent_id=draft["parent_id"])


def submit(draft):
    return dict(inputs=draft["inputs"], mode="rules", draft_revision=draft["revision"],
                parent_id=draft["parent_id"], draft_id=draft["id"])


def test_primary_and_named_persist_independently(app, client, data):
    original = client.put("/api/draft", json=dict(inputs=data, revision=0, parent_id=None)).json
    partial = dict(data, title="   ", contract="  Первая редакция\n",
                   policy="", deal={"amount":"", "acceptance_days":"1", "payment_days":""})
    first = create(client, partial)
    second = create(client, partial)
    assert first["id"] != second["id"]
    store = app.extensions["reports"]
    other = server.create_app(store.path).test_client()
    cookie = client.get_cookie(accounts.COOKIE, path="/api")
    other.set_cookie(accounts.COOKIE, cookie.value, path=cookie.path)
    items = other.get("/api/drafts").json
    assert {row["id"] for row in items} == {first["id"], second["id"]}
    assert all("inputs" not in row for row in items)
    url = "/api/drafts/"+first["id"]
    assert other.get(url).json["inputs"] == partial
    change = {**payload(first), "inputs":dict(partial, title="Обновлён")}
    fresh = other.put(url, json=change).json
    assert fresh["revision"] == 2
    assert client.put(url, json=payload(first)).status_code == 409
    assert client.delete(url, json={"revision":1}).status_code == 409
    assert other.get(url).json == fresh
    assert client.delete(url, json={"revision":2}).status_code == 200
    assert client.put(url, json=payload(first)).status_code == 404
    assert client.get("/api/draft").json == original
    assert client.get("/api/drafts/"+second["id"]).json == second


def test_access_and_invalid_input(app, client, data):
    first = create(client, data)
    stranger = _actor(app, "another")
    url = "/api/drafts/"+first["id"]
    assert app.test_client().get("/api/drafts").status_code == 401
    assert stranger.get("/api/drafts").json == []
    assert stranger.get(url).status_code == 404
    assert stranger.put(url, json=payload(first)).status_code == 404
    assert stranger.delete(url, json={"revision":1}).status_code == 404
    assert stranger.post("/api/reports", json=submit(first)).status_code == 404
    for extra in ({"consent":True}, {"model":"external"}, {"mode":"disputa"}, {"owner_id":"x"}):
        assert client.post("/api/drafts", json=dict(inputs=data,parent_id=None,**extra)).status_code == 400
    assert client.put(url, json={**payload(first),"revision":True}).status_code == 400
    assert client.post("/api/reports", json={**submit(first),"draft_id":None}).status_code == 400
    request = submit(first)
    del request["draft_revision"]
    assert client.post("/api/reports", json=request).status_code == 400
    assert client.get(url).json == first


def test_only_submitted_draft_is_consumed(client, data):
    legacy = client.put("/api/draft", json=dict(inputs=data,revision=0,parent_id=None)).json
    first = create(client, data)
    second = create(client, data)
    assert client.post("/api/reports", json={**submit(first),"mode":"unknown"}).status_code == 400
    assert client.get("/api/drafts/"+first["id"]).json == first
    report = client.post("/api/reports", json=submit(first))
    assert report.status_code == 201
    assert client.get("/api/drafts/"+first["id"]).status_code == 404
    assert client.post("/api/reports", json=submit(first)).status_code == 404
    assert client.get("/api/drafts/"+second["id"]).json == second
    assert client.get("/api/draft").json == legacy
    assert len(client.get("/api/reports").json) == 1


def test_link_and_detach(client, data):
    parent = client.post("/api/reports", json={"inputs":data,"mode":"rules"}).json
    other = client.post("/api/reports", json={"inputs":data,"mode":"rules"}).json
    draft = create(client, data, parent["id"])
    wrong = {**submit(draft), "parent_id":other["id"]}
    assert client.post("/api/reports", json=wrong).status_code == 409
    assert client.post("/api/reports", json=dict(inputs=data, mode="rules", parent_id=parent["id"])).status_code == 201
    assert client.post("/api/reports", json=submit(draft)).status_code == 409
    result = client.post("/api/reports", json={**submit(draft),"parent_id":None})
    assert result.status_code == 201 and result.json["parent_id"] is None


def test_edit_during_analysis_blocks_report(monkeypatch, app, client, data):
    current = create(client, data)
    url = "/api/drafts/"+current["id"]
    initial = server._new_report
    tab = app.test_client()
    cookie = client.get_cookie(accounts.COOKIE, path="/api")
    tab.set_cookie(accounts.COOKIE, cookie.value, path=cookie.path)

    def revise(body):
        assert tab.put(url, json={**payload(current),"inputs":dict(data,title="Новая версия")}).status_code == 200
        return initial(body)

    monkeypatch.setattr(server, "_new_report", revise)
    assert client.post("/api/reports", json=submit(current)).status_code == 409
    assert client.get(url).json["inputs"]["title"] == "Новая версия"
    assert client.get("/api/reports").json == []
