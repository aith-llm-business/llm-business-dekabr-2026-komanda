"""Проверки рабочего пространства с независимыми сессиями на временной базе."""
import json
from review.database import connect as open_store
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from secrets import token_urlsafe
from threading import Barrier, Event

import pytest

from review import accounts, server


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    instance = server.create_app(tmp_path / "workspace.sqlite3")
    instance.config["TESTING"] = True
    return instance


def register(app, name):
    client = app.test_client()
    result = client.post("/api/auth/register", json={
        "name": name, "email": f"{name}@example.test", "password": token_urlsafe(15),
    })
    assert result.status_code == 201
    return client


@pytest.fixture
def admin(app):
    return register(app, "admin")


@pytest.fixture
def owner(app, admin):
    return register(app, "owner")


def another_tab(app, client):
    tab = app.test_client()
    cookie = client.get_cookie(accounts.COOKIE, path="/api")
    tab.set_cookie(accounts.COOKIE, cookie.value, path=cookie.path)
    return tab


@pytest.fixture
def inputs(owner):
    return owner.get("/api/examples").json[0]


def create(owner, data, **extra):
    result = owner.post("/api/reports", json={"inputs": data, "mode": "rules", **extra})
    assert result.status_code == 201, result.json
    return result.json


def path(report):
    return "/api/reports/" + report["id"]


def draft(data, revision=0, parent_id=None):
    return {"inputs": data, "revision": revision, "parent_id": parent_id}


def test_workspace_requires_login_and_matching_tab_session(app, owner, admin):
    guest = app.test_client()
    for url in ("/api/library", "/api/draft", "/api/reports/test/comparison", "/api/reports/test/activity"):
        assert guest.get(url).status_code == 401
    assert guest.put("/api/draft", json={}).status_code == 401
    assert guest.delete("/api/library/test").status_code == 401
    assert guest.post("/api/library", json={}).status_code == 401
    headers = {"X-Sverka-User": admin.get("/api/auth/session").json["user"]["id"]}
    assert owner.get("/api/library", headers=headers).status_code == 401
    assert owner.delete("/api/draft", json={"revision": 0}, headers=headers).status_code == 401


def test_private_library_survives_restart_and_snapshots_preserve_sources(app, owner, admin, inputs):
    docs = []
    for kind in ("template", "policy"):
        doc = {"title": "Внутренний документ № 47", "kind": kind, "text": inputs[kind]}
        result = owner.post("/api/library", json=doc)
        assert result.status_code == 201
        item = result.json
        assert item == dict(doc, id=item["id"], created_at=item["created_at"])
        assert datetime.fromisoformat(item["created_at"]).tzinfo
        docs.insert(0, item)
    report = create(owner, inputs)
    restarted = another_tab(server.create_app(app.extensions["reports"].path), owner)
    assert restarted.get("/api/library").json == docs
    assert admin.get("/api/library").json == []
    url = "/api/library/" + docs[0]["id"]
    assert admin.delete(url).status_code == 404
    assert owner.delete(url).json == {"ok": True}
    assert owner.delete(url).status_code == 404
    assert owner.get("/api/library").json == docs[1:]
    assert restarted.get(path(report)).json["inputs"] == inputs
    audit = json.dumps(admin.get("/api/events").json, ensure_ascii=False)
    assert docs[0]["title"] not in audit and inputs["policy"] not in audit


@pytest.mark.parametrize("changes", [
    {"kind": "contract"}, {"kind": []}, {"text": "1"}, {"text": "А" * 500_001},
    {"text": "файл\x00"}, {"title": "   "}, {"title": "Две\nстроки"}, {"owner_id": "любой"},
])
def test_malformed_library_entry_rejected(admin, changes):
    body = {"title": "Документ", "kind": "policy", "text": "Регламент", **changes}
    assert admin.post("/api/library", json=body).status_code == 400
    assert admin.get("/api/library").json == []


def test_partial_draft_roundtrip_revision_conflict_and_deletion(app, owner, admin, inputs):
    blank = dict(inputs=None, revision=0, updated_at=None, parent_id=None)
    assert owner.get("/api/draft").json == blank
    partial = dict(inputs, title="", template="", policy="Раздел 1\n    ",
                   deal={"amount": "", "payment_days": "1", "acceptance_days": 3})
    body = draft(partial)
    first = owner.put("/api/draft", json=body).json
    assert first["revision"] == 1 and first["inputs"] == partial
    assert datetime.fromisoformat(first["updated_at"]).tzinfo
    restarted = another_tab(server.create_app(app.extensions["reports"].path), owner)
    assert restarted.get("/api/draft").json == first
    assert admin.get("/api/draft").json == blank
    assert admin.delete("/api/draft", json={"revision": 1}).status_code == 409
    assert restarted.put("/api/draft", json=body).status_code == 409
    assert owner.get("/api/draft").json == first
    assert owner.post("/api/reports", json={
        "inputs": partial, "mode": "rules", "draft_revision": 1
    }).status_code == 400
    assert owner.get("/api/draft").json == first
    assert owner.delete("/api/draft", json={"revision": 1}).json == dict(blank, revision=2)
    assert restarted.put("/api/draft", json=draft(inputs, 1)).status_code == 409
    assert restarted.get("/api/draft").json == dict(blank, revision=2)


def test_draft_rejects_forbidden_fields_and_non_integer_revision(owner, inputs):
    body = draft(inputs)
    for changed in (
        {"revision": False}, {"revision": -1}, {"revision": "0"}, {"owner_id": "другой"},
        {"consent": True}, {"mode": "disputa"}, {"inputs": {**inputs, "title": "Я" * 181}},
        {"inputs": dict(inputs, policy="А" * 500_001)}, {"inputs": dict(inputs, contract=False)},
        {"inputs": dict(inputs, deal=dict(inputs["deal"], amount=None))},
        {"inputs": dict(inputs, deal=dict(inputs["deal"], amount="договор"))},
    ):
        result = owner.put("/api/draft", json={**body, **changed})
        assert result.status_code == 400, result.json
    assert owner.get("/api/draft").json["revision"] == 0


def test_submit_consumes_only_requested_draft(owner, inputs, monkeypatch):
    def no_analysis(_):
        pytest.fail("Запуск модели до проверки актуальности черновика")

    monkeypatch.setattr(server.llm, "extract", no_analysis)
    first = owner.put("/api/draft", json=draft(inputs)).json
    independent = create(owner, inputs)
    assert owner.get("/api/draft").json == first
    for changes in ({"draft_revision": 0}, {"parent_id": independent["id"], "draft_revision": 1}):
        body = {"inputs": inputs, "mode": "llm", **changes}
        assert owner.post("/api/reports", json=body).status_code == 409
    create(owner, inputs, draft_revision=first["revision"])
    assert owner.get("/api/draft").json == dict(inputs=None, updated_at=None, revision=2, parent_id=None)
    assert owner.put("/api/draft", json=draft(inputs, 1)).status_code == 409
    assert len(owner.get("/api/reports").json) == 2


def test_concurrent_draft_update_during_analysis_does_not_lose_edits(app, owner, inputs, monkeypatch):
    tab = another_tab(app, owner)
    assert owner.put("/api/draft", json=draft(inputs)).status_code == 200
    started, release = Event(), Event()

    def delayed(_):
        started.set()
        assert release.wait(timeout=10)
        return {}

    monkeypatch.setattr(server.llm, "extract", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(tab.post, "/api/reports", json={
            "mode": "llm", "inputs": inputs, "draft_revision": 1,
        })
        try:
            assert started.wait(timeout=10)
            latest = owner.put("/api/draft", json=draft(dict(inputs, title="Изменён"), 1)).json
        finally:
            release.set()
        assert result.result().status_code == 409
    assert owner.get("/api/reports").json == []
    assert owner.get("/api/draft").json == latest


def test_consumption_and_report_insert_in_one_transaction(app, owner, inputs):
    saved = owner.put("/api/draft", json=draft(inputs)).json
    with app.extensions["reports"].connect(write=True) as db:
        db.execute("""CREATE TRIGGER reject_insert BEFORE INSERT ON reports BEGIN
                        SELECT RAISE(ABORT, 'Нет места');
                      END""")
    result = owner.post("/api/reports", json={"mode": "rules", "inputs": inputs, "draft_revision": 1})
    assert result.status_code == 503
    assert owner.get("/api/draft").json == saved
    assert owner.get("/api/reports").json == []


def test_versions_immutable_signed_decision_and_changed_findings(owner, inputs):
    original = create(owner, inputs)
    url = path(original)
    assert original["version"] == 1 and original["parent_id"] is None
    assert owner.get(url + "/comparison").status_code == 404
    payload = {
        "revision": 1, "decision": "return", "comment": "Обновить условия",
        "findings": [dict(code=f["code"], status="accepted", note="", edited_suggestion="")
                     for f in original["findings"]],
    }
    signed = owner.patch(url, json=payload).json
    changed = inputs["contract"].replace("480 000", "500 000").replace(
        "15 календарных дней после приёмки результата", "30 календарных дней после подписания акта"
    )
    second_data = dict(inputs, title="Договор, редакция 2", contract=changed)
    saved = owner.put("/api/draft", json=draft(second_data, parent_id=original["id"])).json
    new = create(owner, second_data, parent_id=original["id"], draft_revision=saved["revision"])
    assert new["decision"] == "pending" and new["revision"] == 1 and new["version"] == 2
    assert all(f["status"] == "pending" for f in new["findings"])
    assert owner.get(url).json == dict(signed, next_id=new["id"])
    diff = owner.get(path(new) + "/comparison").json
    assert diff["previous_inputs"] == inputs and diff["previous_title"] == original["title"]
    assert {f["code"] for f in diff["added"]} == {"amount"}
    assert {f["code"] for f in diff["resolved"]} == {"payment"}
    assert {f["code"] for f in diff["remaining"]} == {"price_change", "act"}
    assert owner.patch(url, json=dict(payload, revision=2, decision="pending")).status_code == 409
    assert owner.post(url + "/assign", json={"revision": 2, "assignee_id": "x"}).status_code == 409
    assert owner.post("/api/reports", json={
        "mode": "rules", "inputs": inputs, "parent_id": original["id"]
    }).status_code == 409
    third = create(owner, inputs, parent_id=new["id"])
    assert third["version"] == 3 and third["parent_id"] == new["id"]
    rows = owner.get("/api/reports").json
    assert [r["version"] for r in rows] == [3, 2, 1]
    assert [r["next_id"] for r in rows] == [None, third["id"], new["id"]]
    assert owner.get(path(third) + "/comparison").json["previous_inputs"] == second_data


def test_private_version_link_and_activity_after_revocation(owner, admin, inputs):
    original = create(owner, inputs)
    admin_id = admin.get("/api/auth/session").json["user"]["id"]
    latest = create(owner, inputs, parent_id=original["id"])
    url = path(latest)
    assert admin.get(url + "/activity").status_code == 404
    shared = owner.post(url + "/assign", json={"revision": 1, "assignee_id": admin_id}).json
    assert shared["assignee_id"] == admin_id
    for route in (url, url + "/export/json"):
        assert admin.get(route).json["parent_id"] is None
    assert admin.get("/api/reports").json[0]["parent_id"] is None
    assert admin.get(path(original)).status_code == 404
    assert admin.get(url + "/comparison").status_code == 404
    assert owner.get(url + "/comparison").json["parent_id"] == original["id"]
    for actor, status in ((admin, 404), (owner, 409)):
        assert actor.post("/api/reports", json={
            "inputs": inputs, "mode": "rules", "parent_id": latest["id"]
        }).status_code == status
        assert actor.put("/api/draft", json=draft(inputs, parent_id=latest["id"])).status_code == status
    events = admin.get(url + "/activity").json
    assert [e["actor"] for e in events] == ["admin", "owner", "owner"]
    assert all(set(e) == {"at", "actor", "action"} for e in events)
    assert owner.post(url + "/assign", json={"revision": 2, "assignee_id": None}).status_code == 200
    assert admin.get(url + "/activity").status_code == 404
    assert admin.get(url + "/comparison").status_code == 404
    assert admin.get(url).status_code == 404
    assert owner.get(url + "/activity").json[0]["action"] == "Отозван доступ к проверке"


def test_concurrent_creation_single_successor(app, owner, inputs, monkeypatch):
    original = create(owner, inputs)
    barrier = Barrier(2)

    def synchronized(_):
        barrier.wait(timeout=10)
        return {}

    monkeypatch.setattr(server.llm, "extract", synchronized)
    body = {"mode": "llm", "inputs": inputs, "parent_id": original["id"]}
    tabs = [another_tab(app, owner) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda tab: tab.post("/api/reports", json=body), tabs))
    assert sorted(response.status_code for response in responses) == [201, 409]
    rows = owner.get("/api/reports").json
    assert [row["version"] for row in rows] == [2, 1]
    assert rows[1]["next_id"] == rows[0]["id"]
    with closing(open_store(app.extensions["reports"].path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

def test_draft_of_superseded_version_can_be_detached_by_owner(owner, inputs):
    original = create(owner, inputs)
    saved = owner.put("/api/draft", json=draft(inputs, parent_id=original["id"])).json
    updated = create(owner, inputs, parent_id=original["id"])
    payload = {"mode": "rules", "inputs": inputs, "draft_revision": saved["revision"]}
    for linked in (original, updated):
        assert owner.post("/api/reports", json={
            **payload, "parent_id": linked["id"]
        }).status_code == 409
    assert owner.get("/api/draft").json == saved
    fresh = create(owner, inputs, draft_revision=saved["revision"], parent_id=None)
    assert fresh["parent_id"] is None and fresh["version"] == 1
    assert owner.get(path(original)).json["next_id"] == updated["id"]
    assert owner.get("/api/draft").json["inputs"] is None


def test_recheck_assignment_during_analysis_is_revalidated(app, owner, admin, inputs, monkeypatch):
    original = create(owner, inputs)
    url = path(original)
    target = admin.get("/api/auth/session").json["user"]["id"]
    tab = another_tab(app, owner)
    started, release = Event(), Event()

    def delayed(_):
        started.set()
        assert release.wait(timeout=10)
        return {}

    monkeypatch.setattr(server.llm, "extract", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(tab.post, "/api/reports", json={
            "mode": "llm", "inputs": inputs, "parent_id": original["id"]
        })
        try:
            assert started.wait(timeout=10)
            assigned = owner.post(url + "/assign", json={"revision": 1, "assignee_id": target})
            assert assigned.status_code == 200
        finally:
            release.set()
        assert result.result().status_code == 409
    assert owner.get(url).json == assigned.json
    assert len(owner.get("/api/reports").json) == 1
