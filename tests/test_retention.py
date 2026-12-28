"""Настройка сроков и очистка личных данных во временной базе."""
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

from itsdangerous import TimestampSigner
import pytest

from review import retention
from review.server import create_app

BASE = "/api/retention"
INPUTS = dict(
    title="Вымышленный договор",
    contract="1. Исполнитель оказывает консультационные услуги. 2. Стоимость услуг — 10 000 руб.",
    template="1. Исполнитель оказывает консультационные услуги.",
    policy="1. Оплата производится в течение 10 рабочих дней с подписания акта.",
    deal=dict(amount=10000, acceptance_days=5, payment_days=10),
)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    instance = create_app(tmp_path / "test.sqlite3")
    instance.testing = True
    return instance


def register(app, name):
    client = app.test_client()
    credentials = dict(email=f"{name}@example.test", password=token_urlsafe(16))
    response = client.post("/api/auth/register", json=dict(credentials, name=name))
    assert response.status_code == 201
    return client, response.json["user"]["id"], credentials


@pytest.fixture
def client(app):
    return register(app, "owner")[0]


def create_report(client, parent_id=None):
    data = dict(inputs=INPUTS, mode="rules")
    if parent_id:
        data["parent_id"] = parent_id
    response = client.post("/api/reports", json=data)
    assert response.status_code == 201, response.json
    return response.json


def create_draft(client, parent_id=None):
    response = client.post("/api/drafts", json=dict(inputs=INPUTS, parent_id=parent_id))
    assert response.status_code == 201, response.json
    return response.json


def preview(client, reports=(), drafts=()):
    return client.post(BASE + "/preview", json=dict(reports=list(reports), drafts=list(drafts)))


def remove(client, token):
    return client.post(BASE + "/delete", json=dict(token=token))


def test_deadlines_assist_cleanup_but_never_delete_automatically(app, client):
    completed = create_report(client)
    closed = client.patch("/api/reports/" + completed["id"], json=dict(
        revision=completed["revision"], decision="forward", comment="",
        findings=[dict(code=item["code"], status="accepted", note="", edited_suggestion="")
                  for item in completed["findings"]],
    ))
    assert closed.status_code == 200, closed.json
    pending = create_report(client)
    draft = create_draft(client)
    original = client.get(BASE)
    assert original.headers["Cache-Control"] == "no-store"
    assert original.json["report_days"] is None
    assert original.json["draft_days"] is None
    assert original.json["revision"] == 0

    good = dict(report_days=30, draft_days=15, revision=0)
    assert client.put(BASE, json=dict(good, report_days=True)).status_code == 400
    assert client.put(BASE, json=dict(good, draft_days=3651)).status_code == 400
    assert client.put(BASE, json=good).status_code == 200
    assert client.put(BASE, json=good).status_code == 409

    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    store = app.extensions["reports"]
    with store.connect(write=True) as db:
        db.execute("UPDATE reports SET created_at=?", (old,))
        db.execute("UPDATE events SET at=? WHERE report_id IS NOT NULL", (old,))
        db.execute("UPDATE named_drafts SET updated_at=?", (old,))
    state = client.get(BASE).json
    reports = {row["id"]: row for row in state["reports"]}
    assert reports[completed["id"]]["due"] is True
    assert reports[pending["id"]]["due"] is False
    assert state["drafts"][0]["due"] is True
    assert "inputs" not in state["drafts"][0]
    assert client.get("/api/drafts/" + draft["id"]).status_code == 200

    with store.connect(write=True) as db:
        db.execute("UPDATE events SET at=? WHERE report_id=?", (
            datetime.now(timezone.utc).isoformat(), completed["id"]
        ))
    assert not any(row["due"] for row in client.get(BASE).json["reports"])


def test_delete_chain_with_drafts_and_events_in_one_transaction(app, client):
    first = create_report(client)
    second = create_report(client, first["id"])
    unrelated = create_report(client)
    draft = create_draft(client, second["id"])
    old = client.put("/api/draft", json=dict(inputs=INPUTS, revision=0, parent_id=second["id"]))
    assert old.status_code == 200
    assert preview(client, reports=[first["id"]]).status_code == 409
    assert preview(client, reports=[first["id"]], drafts=[draft["id"]]).status_code == 409

    result = preview(client, reports=[first["id"]], drafts=[draft["id"], "legacy"])
    assert result.status_code == 200, result.json
    token = result.json["token"]
    counts = dict(report_count=1, version_count=2, draft_count=2, event_count=2)
    assert result.json == dict(counts, token=token)
    assert remove(client, token).json == counts
    assert remove(client, token).status_code == 409
    assert client.get("/api/reports/" + first["id"]).status_code == 404
    assert client.get("/api/reports/" + second["id"]).status_code == 404
    assert client.get("/api/reports/" + unrelated["id"]).status_code == 200
    assert client.get("/api/drafts/" + draft["id"]).status_code == 404
    assert client.get("/api/draft").json["inputs"] is None
    assert client.get("/api/draft").json["revision"] == old.json["revision"] + 1
    assert client.put("/api/draft", json=dict(inputs=INPUTS, revision=old.json["revision"],
                                             parent_id=None)).status_code == 409
    store = app.extensions["reports"]
    with store.connect() as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert not db.execute("SELECT id FROM events WHERE report_id IN (?,?)",
                              (first["id"], second["id"])).fetchall()
        event = db.execute("SELECT action, report_id FROM events ORDER BY id DESC LIMIT 1").fetchone()
        assert event["report_id"] is None and INPUTS["title"] not in event["action"]


def test_assignment_and_scope_cannot_be_bypassed(app, client):
    approver, approver_id, _ = register(app, "approver")
    admin_response = client.patch("/api/users/" + approver_id, json={"role": "approver"})
    assert admin_response.status_code == 200
    report = create_report(client)
    token = preview(client, reports=[report["id"]]).json["token"]
    assert client.post("/api/reports/" + report["id"] + "/assign",
                       json=dict(assignee_id=approver_id, revision=report["revision"])).status_code == 200
    assert client.get(BASE).json["reports"][0]["blocked"]
    assert approver.get(BASE).json["reports"] == []
    assert preview(approver, reports=[report["id"]]).status_code == 404
    assert remove(approver, token).status_code == 409
    assert remove(client, token).status_code == 409
    assert approver.get("/api/reports/" + report["id"]).status_code == 200
    colleague_draft = create_draft(approver)
    assert preview(client, drafts=[colleague_draft["id"]]).status_code == 404


def test_confirmation_is_bound_to_session_and_fresh_state(app):
    client, _, credentials = register(app, "owner")
    another = app.test_client()
    assert another.get(BASE).status_code == 401
    assert another.post("/api/auth/login", json=credentials).status_code == 200
    draft = create_draft(client)
    token = preview(client, drafts=[draft["id"]]).json["token"]
    assert remove(another, token).status_code == 409
    assert client.put("/api/drafts/" + draft["id"], json=dict(
        inputs=dict(INPUTS, title="Новая редакция черновика"), parent_id=None, revision=draft["revision"]
    )).status_code == 200
    assert remove(client, token).status_code == 409
    assert client.get("/api/drafts/" + draft["id"]).status_code == 200

    report = create_report(client)
    token = preview(client, reports=[report["id"]]).json["token"]
    descendant = create_report(client, report["id"])
    assert remove(client, token).status_code == 409
    assert client.get("/api/reports/" + descendant["id"]).status_code == 200
    assert preview(client, reports=[report["id"], report["id"]]).status_code == 400
    assert remove(client, "invalid-token").status_code == 409


def test_confirmation_expiry_preserves_data(app, monkeypatch):
    client, _, _ = register(app, "owner")
    draft = create_draft(client)
    stamp = TimestampSigner.get_timestamp(None)
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: stamp)
    token = preview(client, drafts=[draft["id"]]).json["token"]
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: stamp + retention.PREVIEW_SECONDS + 1)
    assert remove(client, token).status_code == 409
    assert client.get("/api/drafts/" + draft["id"]).status_code == 200
