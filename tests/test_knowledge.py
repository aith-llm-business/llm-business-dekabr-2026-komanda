"""Предложения, независимое одобрение и снимки базы знаний. Локальные фиктивные данные."""
from io import BytesIO
import json
from pathlib import Path
from secrets import token_urlsafe
from zipfile import ZipFile

import pytest
from werkzeug.exceptions import BadRequest

from review import backup, knowledge, server


def user(app, nick):
    client = app.test_client()
    credentials = dict(email=f"{nick}@example.test", password=token_urlsafe(16))
    result = client.post("/api/auth/register", json=dict(credentials, name=nick))
    assert result.status_code == 201
    client.uid = result.json["user"]["id"]
    client.credentials = credentials
    return client


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(knowledge, "today", lambda: "2027-01-02")
    monkeypatch.setenv("SVERKA_ENCODER", "off")
    value = server.create_app(tmp_path / "knowledge.sqlite3")
    value.config["TESTING"] = True
    return value


@pytest.fixture
def pair(app):
    return user(app, "director"), user(app, "owner")


def proposal(**kwargs):
    return {
        "counterparty": "test-01", "topic": "payment", "kind": "exception",
        "term": "Разрешён срок оплаты 45 дней при отдельном согласии.",
        "source": "Решение дирекции № 17, п. 2", "basis": "Действует квартальный график расчётов.",
        "valid_from": "2027-01-02", "valid_until": "2027-01-05", **kwargs,
    }


def propose(client, **kwargs):
    result = client.post("/api/knowledge", json=proposal(**kwargs))
    assert result.status_code == 201, result.json
    return result.json["entries"][0]


def decide(client, entry, action="approve", **kwargs):
    data = {"action": action, "revision": entry["revision"], "note": "Сверено с протоколом.", **kwargs}
    return client.post("/api/knowledge/"+entry["id"]+"/decision", json=data)


def share(client, entry, *readers):
    return client.put("/api/knowledge/"+entry["id"]+"/readers",
                      json=dict(revision=entry["revision"], readers=list(readers)))


def report(client, key="TEST-01", **kwargs):
    data = json.loads((Path(__file__).parents[1] / "examples/01-discrepancies.json").read_bytes())
    body = dict(inputs=data, mode="rules", **kwargs)
    if key is not None:
        body["counterparty"] = key
    result = client.post("/api/reports", json=body)
    assert result.status_code == 201, result.json
    return result.json


def test_separate_proposal_approval_and_archive(app, pair):
    admin, owner = pair
    outsider = user(app, "outside")
    assert app.test_client().get("/api/knowledge").status_code == 401
    entry = propose(owner)
    assert entry["counterparty"] == "TEST-01"
    assert entry["state"] == "pending" and entry["actions"] == ["withdraw"]
    assert decide(owner, entry).status_code == 403
    assert decide(outsider, entry).status_code == 404
    assert outsider.get("/api/knowledge").json["entries"] == []
    assert report(owner)["knowledge"]["entries"] == []
    assert decide(admin, entry, note=" ").status_code == 400
    assert decide(admin, entry, revision=True).status_code == 400
    assert decide(admin, entry, term="Другая редакция").status_code == 400
    approved, = decide(admin, entry).json["entries"]
    assert approved["decided_by"] == "director" and approved["revision"] == 2
    assert approved["state"] == "active"
    assert decide(admin, entry, "reject").status_code == 409
    assert decide(owner, approved, "revoke").status_code == 403
    assert report(outsider)["knowledge"]["entries"] == []
    assert outsider.get("/api/knowledge/codes").json == []
    assert owner.get("/api/knowledge/codes").json == ["TEST-01"]
    assert "TEST-01" not in admin.get("/api/events").get_data(as_text=True)
    own_admin = propose(admin, topic="act")
    assert decide(admin, own_admin).status_code == 403
    assert decide(admin, own_admin, "withdraw").json["entries"][0]["state"] == "withdrawn"
    declined = propose(owner, kind="practice")
    assert decide(admin, declined, "reject").json["entries"][0]["state"] == "rejected"


def test_named_grant_reset_and_encrypted_backup(app, pair, tmp_path):
    admin, owner = pair
    reader = user(app, "reader")
    entry = propose(owner)
    assert share(admin, entry, reader.uid).status_code == 409
    approved, = decide(admin, entry).json["entries"]
    assert share(owner, approved, reader.uid).status_code == 403
    for invalid in [(owner.uid,), (admin.uid,), ("missing",), (reader.uid, reader.uid), ([],)]:
        assert share(admin, approved, *invalid).status_code == 400
    shared, = share(admin, approved, reader.uid).json["entries"]
    assert shared["readers"] == [reader.uid]
    item, = reader.get("/api/knowledge").json["entries"]
    assert not ({"readers", "author_id", "note", "author"} & item.keys())
    assert item["actions"] == []
    assert report(reader)["knowledge"]["entries"][0]["source"] == proposal()["source"]
    assert share(admin, approved).status_code == 409
    assert share(admin, shared).status_code == 200
    assert report(reader)["knowledge"]["entries"] == []
    current, = admin.get("/api/knowledge").json["entries"]
    share(admin, current, reader.uid)
    copied = tmp_path / "local-copy.sqlite3"
    backup.copy_local(app.extensions["reports"].path, copied)
    restored = server.create_app(copied).test_client()
    assert restored.get("/api/knowledge").status_code == 401
    assert restored.post("/api/auth/login", json=reader.credentials).status_code == 200
    assert restored.get("/api/knowledge/codes").json == ["TEST-01"]


def test_grant_role_is_verified_at_decision(app, pair):
    admin, owner = pair
    approver = user(app, "expert")
    record = propose(owner)
    url = "/api/users/"+approver.uid
    assert admin.patch(url, json=dict(role="approver")).status_code == 200
    assert approver.get("/api/knowledge").json["entries"][0]["actions"] == ["approve", "reject"]
    assert admin.patch(url, json=dict(role="employee")).status_code == 200
    assert decide(approver, record).status_code == 404
    assert admin.patch(url, json=dict(role="approver")).status_code == 200
    approved, = decide(approver, record).json["entries"]
    assert approved["decided_by"] == "expert"
    assert share(approver, approved).status_code == 403
    assert decide(approver, approved, "revoke", note="Изменился порядок.").status_code == 200


def test_snapshot_is_a_reference_not_automatic_approval(app, pair):
    admin, owner = pair
    clean = report(owner, None)
    assert "knowledge" not in clean
    item, = decide(admin, propose(owner)).json["entries"]
    assert report(owner, "TEST-010")["knowledge"]["entries"] == []
    checked = report(owner, " test-01 ")
    assert checked["findings"] == clean["findings"]
    assert checked["decision"] == "pending"
    snapshot = checked["knowledge"]
    row, = snapshot["entries"]
    assert row["related"] == ["payment"] and row["id"] == item["id"]
    assert "note" not in row and "author" not in row
    assert snapshot["as_of"] == "2027-01-02"
    url = "/api/reports/" + checked["id"]
    status = "/api/knowledge/reports/"+checked["id"]+"/status"
    assert owner.get(status).json["states"][row["id"]] == "active"
    assert admin.get(status).status_code == 404
    delegated = owner.post(url+"/assign", json=dict(revision=1, assignee_id=admin.uid))
    assert delegated.json["knowledge"] == snapshot
    assert admin.get(status).json["states"][row["id"]] == "active"
    assert owner.post(url+"/assign", json=dict(revision=2, assignee_id=None)).status_code == 200
    assert admin.get(status).status_code == 404
    revoked, = decide(admin, item, "revoke", note="Изменены основания.").json["entries"]
    assert revoked["state"] == "revoked" and revoked["note"] != revoked["revocation"]
    assert owner.get(status).json["states"][row["id"]] == "revoked"
    assert owner.get(url).json["knowledge"] == snapshot
    assert report(owner, parent_id=checked["id"])["knowledge"]["entries"] == []
    # Внутренние условия не раскрываются контрагенту автоматически.
    for extension in ("docx", "protocol-docx"):
        response = owner.get(url+"/export/"+extension)
        assert response.status_code == 200
        with ZipFile(BytesIO(response.data)) as doc:
            xml = doc.read("word/document.xml").decode()
            assert "TEST-01" not in xml and row["basis"] not in xml
    assert json.loads(owner.get(url+"/export/json").data)["knowledge"] == snapshot


def test_dates_overlap_and_separate_topics(pair, monkeypatch):
    admin, owner = pair
    entry = propose(owner, valid_from="2027-01-03")
    assert decide(admin, entry).json["entries"][0]["state"] == "planned"
    assert owner.get("/api/knowledge/codes").json == []
    assert report(owner)["knowledge"]["entries"] == []
    overlap = propose(owner, valid_from="2027-01-05", valid_until="2027-01-07")
    assert decide(admin, overlap).status_code == 409
    assert decide(admin, propose(owner, valid_from="2027-01-06", valid_until="2027-01-07")).status_code == 200
    assert decide(admin, propose(owner, kind="practice")).status_code == 200
    assert decide(admin, propose(owner, topic="privacy")).status_code == 200
    for day in ("2027-01-03", "2027-01-05"):
        monkeypatch.setattr(knowledge, "today", lambda: day)
        entries = report(owner)["knowledge"]["entries"]
        assert len(entries) == 3
        assert {(r["topic"], r["kind"]) for r in entries} == {
            ("privacy","exception"), ("payment","practice"), ("payment","exception")}
    monkeypatch.setattr(knowledge, "today", lambda: "2027-01-06")
    assert len(report(owner)["knowledge"]["entries"]) == 1
    monkeypatch.setattr(knowledge, "today", lambda: "2027-01-08")
    assert owner.get("/api/knowledge/codes").json == []
    assert decide(admin, overlap).status_code == 409
    assert {r["state"] for r in owner.get("/api/knowledge").json["entries"]} == {"expired"}


def test_data_validation_and_no_snapshot_injection(pair):
    _, owner = pair
    for fields in ({"topic":"unknown"}, {"topic":[]}, {"kind":"history"}, {"counterparty":""},
                   {"valid_from":"2027-01-01"}, {"valid_until":"2027-02-30"}, {"state":"approved"},
                   {"valid_from":"2027-01-06"}, {"valid_until":False}, {"basis":" "},
                   {"term":"А"*1201}, {"source":"Строка\nи ещё одна"}):
        assert owner.post("/api/knowledge", json=proposal(**fields)).status_code == 400, fields
    data = json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_bytes())
    for injected in ({"knowledge":{}}, {"counterparty":["TEST-01"]}, {"counterparty":"ТЕST-1"}):
        body = {"mode":"rules", "inputs":data, **injected}
        assert owner.post("/api/reports", json=body).status_code == 400
    assert owner.get("/api/knowledge").json["entries"] == []


@pytest.mark.parametrize("value", [False, {}, "-test", "ЛАТ-A", "компания 1", "x"*49, "x\x00", "x\u200b"])
def test_counterparty_validation(value):
    with pytest.raises(BadRequest):
        knowledge.counterparty(value)
