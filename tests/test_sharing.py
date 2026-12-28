"""Права на отчёт проверяются в независимых браузерных сессиях."""

from datetime import datetime
from secrets import token_urlsafe
from typing import NamedTuple

import pytest
from flask.testing import FlaskClient

from review.server import create_app


class Account(NamedTuple):
    client: FlaskClient
    id: str
    name: str


def register(app, name, role="employee"):
    client = app.test_client()
    email = f"{name}@example.org"
    response = client.post("/api/auth/register", json={
        "name": name, "email": email, "password": token_urlsafe(16),
    })
    assert response.status_code in (200, 201)
    user = response.get_json()["user"]
    assert user["role"] == role and user["name"] == name and user["email"] == email
    return Account(client, user["id"], name)


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path / "sharing.sqlite3")
    app.config["TESTING"] = True
    return app


@pytest.fixture
def admin(app):
    return register(app, "admin", role="admin")


@pytest.fixture
def owner(app, admin):
    return register(app, "owner")


@pytest.fixture
def approver(app, admin):
    account = register(app, "reviewer")
    response = admin.client.patch(f"/api/users/{account.id}", json={"role": "approver"})
    assert response.status_code == 200
    return account


def create_report(account):
    inputs = account.client.get("/api/examples").get_json()[0]
    response = account.client.post("/api/reports", json={"inputs": inputs, "mode": "rules"})
    assert response.status_code == 201
    report = response.get_json()
    assert report["owner_id"] == account.id and report["assignee_id"] is None
    return report


@pytest.fixture
def report(owner):
    return create_report(owner)


def url(report):
    return f"/api/reports/{report['id']}"


def history(account):
    response = account.client.get("/api/reports")
    assert response.status_code == 200
    return {row["id"] for row in response.get_json()}


def decisions(report):
    return {
        "revision": report["revision"], "decision": "pending", "comment": "Сверить оплату",
        "findings": [
            {key: item[key] for key in ("code", "status", "note", "edited_suggestion")}
            for item in report["findings"]
        ],
    }


def assign(account, report, assignee_id):
    return account.client.post(url(report) + "/assign", json={
        "revision": report["revision"], "assignee_id": assignee_id,
    })


def change_assignee(owner, report, assignee_id):
    response = assign(owner, report, assignee_id)
    assert response.status_code == 200
    changed = response.get_json()
    assert changed["revision"] == report["revision"] + 1
    assert changed["owner_id"] == owner.id and changed["assignee_id"] == assignee_id
    for key in ("id", "inputs", "findings", "comment", "decision"):
        assert changed[key] == report[key]
    return changed


def assert_no_access(client, report, status):
    path = url(report)
    assert client.get(path).status_code == status
    assert client.patch(path, json=decisions(report)).status_code == status
    for fmt in ("pdf", "docx", "json"):
        assert client.get(f"{path}/export/{fmt}").status_code == status


def test_anonymous_access_denied(app, report, admin):
    guest = app.test_client()
    for path in ("/api/reports", "/api/evaluation/examples", "/api/events"):
        assert guest.get(path).status_code == 401
    payload = {"inputs": report["inputs"], "mode": "rules"}
    assert guest.post("/api/reports", json=payload).status_code == 401
    assignment = {"revision": report["revision"], "assignee_id": admin.id}
    assert guest.post(url(report) + "/assign", json=assignment).status_code == 401
    assert_no_access(guest, report, 401)


def test_roles_do_not_grant_access_to_other_reports(app, owner, report, admin, approver):
    colleague = register(app, "colleague")
    for account in (colleague, approver, admin):
        assert history(account) == set()
        assert_no_access(account.client, report, 404)
        assert 400 <= assign(account, report, admin.id).status_code < 500
    assert history(owner) == {report["id"]}
    assert owner.client.get(url(report)).get_json() == report


def test_invalid_recipient_and_forged_ownership_leave_report_unchanged(app, owner, report, admin):
    colleague = register(app, "colleague")
    for recipient in (colleague.id, "missing", True, []):
        assert 400 <= assign(owner, report, recipient).status_code < 500
    for key in ("owner_id", "assignee_id"):
        body = {**decisions(report), key: admin.id}
        assert 400 <= owner.client.patch(url(report), json=body).status_code < 500
    assert owner.client.get(url(report)).get_json() == report
    assert history(colleague) == history(admin) == set()
    admin_report = create_report(admin)
    assert 400 <= assign(admin, admin_report, admin.id).status_code < 500


def test_assignee_edits_and_decides_while_owner_reads(owner, report, approver, admin):
    shared = change_assignee(owner, report, approver.id)
    path = url(shared)
    assert history(owner) == history(approver) == {shared["id"]}
    assert_no_access(admin.client, shared, 404)
    assert 400 <= owner.client.patch(path, json=decisions(shared)).status_code < 500
    assert 400 <= assign(owner, shared, admin.id).status_code < 500
    assert 400 <= assign(approver, shared, None).status_code < 500
    assert 400 <= assign(approver, shared, admin.id).status_code < 500
    assert owner.client.get(path).get_json() == shared
    assert approver.client.get(path + "/export/json").get_json()["id"] == shared["id"]

    edit = decisions(shared)
    edit["findings"][0]["status"] = "accepted"
    response = approver.client.patch(path, json=edit)
    assert response.status_code == 200
    edited = response.get_json()
    assert edited["revision"] == shared["revision"] + 1
    assert edited["findings"][0]["status"] == "accepted"
    assert owner.client.get(path).get_json()["comment"] == edit["comment"]
    assert approver.client.patch(path, json=edit).status_code == 409

    finish = decisions(edited)
    finish["decision"] = "return"
    for item in finish["findings"]:
        item["status"] = "accepted"
    response = approver.client.patch(path, json=finish)
    assert response.status_code == 200
    final = response.get_json()
    assert final["decision"] == "return" and final["owner_id"] == owner.id
    assert 400 <= approver.client.patch(path, json=decisions(final)).status_code < 500
    saved = owner.client.get(path).get_json()
    for key in ("decision", "revision", "findings", "comment", "inputs"):
        assert saved[key] == final[key]


def test_assignment_requires_current_revision_and_pending_decision(owner, report, admin):
    edit = decisions(report)
    for item in edit["findings"]:
        item["status"] = "accepted"
    response = owner.client.patch(url(report), json=edit)
    assert response.status_code == 200
    edited = response.get_json()
    assert assign(owner, report, admin.id).status_code == 409
    response = owner.client.patch(url(report), json=dict(decisions(edited), decision="forward"))
    assert response.status_code == 200
    final = response.get_json()
    assert 400 <= assign(owner, final, admin.id).status_code < 500
    assert owner.client.get(url(report)).get_json() == final
    assert history(admin) == set()


def test_revocation_removes_direct_access_and_preserves_latest_edit(owner, report, admin):
    personal = create_report(admin)
    shared = change_assignee(owner, report, admin.id)
    assert history(admin) == {personal["id"], shared["id"]}
    assert assign(owner, report, None).status_code == 409
    response = admin.client.patch(url(shared), json=decisions(shared))
    assert response.status_code == 200
    edited = response.get_json()
    assert assign(owner, shared, None).status_code == 409
    assert owner.client.get(url(shared)).get_json()["revision"] == edited["revision"]

    revoked = change_assignee(owner, edited, None)
    assert history(admin) == {personal["id"]}
    assert_no_access(admin.client, revoked, 404)
    assert admin.client.patch(url(edited), json=decisions(edited)).status_code == 404
    assert owner.client.get(url(report)).get_json() == revoked
    update = dict(decisions(revoked), comment="Срок оплаты проверен")
    assert owner.client.patch(url(revoked), json=update).status_code == 200


def test_audit_shows_own_actions_and_admin_sees_both_actors(owner, report, approver, admin):
    shared = change_assignee(owner, report, approver.id)
    response = approver.client.patch(url(shared), json=decisions(shared))
    assert response.status_code == 200
    assert approver.client.get(url(shared) + "/export/json").status_code == 200
    change_assignee(owner, response.get_json(), None)

    def events(account):
        response = account.client.get("/api/events")
        assert response.status_code == 200
        rows = response.get_json()
        if account != admin:
            assert all(row["actor"] == account.name for row in rows)
        return [row for row in rows if row["report_id"] == report["id"]]

    created_assigned_revoked = events(owner)
    reviewed_exported = events(approver)
    assert len(created_assigned_revoked) == 3 and len(reviewed_exported) == 2
    assert any("JSON" in row["action"].upper() for row in reviewed_exported)
    log = events(admin)
    assert [row for row in log if row["actor"] == owner.name] == created_assigned_revoked
    assert [row for row in log if row["actor"] == approver.name] == reviewed_exported
    for row in log:
        assert row["action"].strip()
        datetime.fromisoformat(row["at"].replace("Z", "+00:00"))
