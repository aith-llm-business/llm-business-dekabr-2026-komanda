"""Маршрут договора, границы доступа и согласованность состояний на временной базе."""
from datetime import date, timedelta

import pytest

from review import approval, storage
from test_sharing import (
    admin, app, approver, assign, decisions, owner, register, report, url,
)


@pytest.fixture
def second(app, admin):
    account = register(app, "reviewer2")
    assert admin.client.patch(f"/api/users/{account.id}", json={"role": "approver"}).status_code == 200
    return account


def setup(owner, report, *targets, due_on=None):
    return owner.client.post(url(report) + "/approval", json={
        "revision": report["revision"], "stages": [
            {"title": f"Этап {index+1}", "assignee_id": account.id, "due_on": due_on}
            for index, account in enumerate(targets)
        ]
    })


def route(account, report, action, **fields):
    return account.client.post(url(report) + "/approval/action", json={
        "revision": report["revision"], "action": action, **fields
    })


def read(owner, report):
    response = owner.client.get(url(report))
    assert response.status_code == 200
    return response.json


def accept_findings(applicant, report):
    body = decisions(report)
    for row in body["findings"]:
        row["status"] = "accepted"
    response = applicant.client.patch(url(report), json=body)
    assert response.status_code == 200, response.json
    return response.json


def test_route_moves_access_and_keeps_history(owner, report, approver, second):
    due_on = date.today().isoformat()
    created = setup(owner, report, approver, second, due_on=due_on)
    assert created.status_code == 200
    active = created.json
    assert active["assignee_id"] == approver.id
    assert active["approval"]["active_index"] == 0
    assert active["approval"]["stages"][0]["due_on"] == due_on
    assert [row["status"] for row in active["approval"]["stages"]] == ["active", "waiting"]
    assert owner.client.get("/api/reports").json[0]["approval_due_on"] == due_on
    assert second.client.get(url(report)).status_code == 404
    assert owner.client.patch(url(report), json=decisions(active)).status_code == 403
    assert assign(owner, active, None).status_code == 409
    assert route(owner, active, "approve").status_code == 403
    assert route(approver, active, "approve").status_code == 400
    assert route(approver, active, "cancel").status_code == 403
    checked = accept_findings(approver, active)
    skip = {**decisions(checked), "decision": "forward"}
    assert approver.client.patch(url(report), json=skip).status_code == 409
    assert route(approver, active, "approve").status_code == 409
    first = route(approver, checked, "approve", comment="Условия оплаты сверены")
    assert first.status_code == 200 and first.json == {"access_revoked": True}
    assert route(approver, checked, "approve").status_code == 404
    assert approver.client.get(url(report) + "/export/json").status_code == 404

    advanced = read(second, report)
    assert advanced["approval"]["active_index"] == 1
    assert advanced["assignee_id"] == second.id and advanced["decision"] == "pending"
    assert advanced["approval"]["stages"][0]["comment"] == "Условия оплаты сверены"
    assert advanced["approval"]["stages"][0]["completed_at"]
    approved = route(second, advanced, "approve")
    assert approved.status_code == 200 and approved.json == {"access_revoked": True}
    assert second.client.get(url(report)).status_code == 404
    final = read(owner, report)
    assert final["approval"]["status"] == "approved" and final["approval"]["active_index"] is None
    assert [row["status"] for row in final["approval"]["stages"]] == ["approved", "approved"]
    assert final["decision"] == "forward" and final["assignee_id"] is None
    assert owner.client.patch(url(report), json={**decisions(final), "comment": final["comment"]}).status_code == 409
    next_version = owner.client.post("/api/reports", json={
        "mode": "rules", "inputs": report["inputs"], "parent_id": report["id"]
    })
    assert next_version.status_code == 201 and not next_version.json.get("approval")
    assert read(owner, report)["approval"]["status"] == "approved"


def test_reassign_for_blocked_and_future_reviewer(owner, report, approver, second, admin):
    active = setup(owner, report, approver, second).json
    # Будущий согласующий ещё не получил доступ. Его роль можно изменить.
    assert admin.client.patch(f"/api/users/{second.id}", json={"role": "employee"}).status_code == 200
    checked = accept_findings(approver, active)
    assert route(approver, checked, "approve").status_code == 409
    owner_state = read(owner, report)
    assert owner_state["approval"]["stages"][1]["available"] is False
    assert owner_state["approval"]["stages"][0]["status"] == "active"

    replaced = route(owner, owner_state, "reassign", assignee_id=admin.id, stage_index=1)
    assert replaced.status_code == 200
    assert replaced.json["assignee_id"] == approver.id
    assert admin.client.get(url(report)).status_code == 404
    assert route(approver, checked, "approve").status_code == 409

    # Блокируем применённый сеансом аккаунт через политику хранения пользователей.
    # Тестовое обновление выполняется в изолированной базе.
    with owner.client.application.extensions["reports"].connect(write=True) as db:
        db.execute("UPDATE users SET suspended=1 WHERE id=?", (approver.id,))
    assert approver.client.get(url(report)).status_code == 401
    assert admin.client.patch(f"/api/users/{second.id}", json={"role": "approver"}).status_code == 200
    state = read(owner, report)
    assert state["approval"]["stages"][0]["available"] is False
    recovered = route(owner, state, "reassign", assignee_id=second.id)
    assert recovered.status_code == 200 and recovered.json["assignee_id"] == second.id
    assert route(second, recovered.json, "approve").status_code == 200
    assert read(admin, report)["approval"]["active_index"] == 1


def test_return_requires_comment_and_cascades_on_cleanup(owner, report, approver, second):
    active = setup(owner, report, approver, second).json
    assert route(approver, active, "return", comment=" ").status_code == 400
    returned = route(approver, active, "return", comment="Уточните реквизиты")
    assert returned.status_code == 200 and returned.json == {"access_revoked": True}
    final = read(owner, report)
    assert final["decision"] == "return" and final["comment"] == "Уточните реквизиты"
    assert [row["status"] for row in final["approval"]["stages"]] == ["returned", "cancelled"]
    assert any(row["status"] == "pending" for row in final["findings"])
    confirm = owner.client.post("/api/retention/preview", json={"reports": [report["id"]], "drafts": []})
    assert confirm.status_code == 200
    assert owner.client.post("/api/retention/delete", json={"token": confirm.json["token"]}).status_code == 200
    with owner.client.application.extensions["reports"].connect() as db:
        assert db.execute("SELECT COUNT(*) FROM approval_routes").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM approval_stages").fetchone()[0] == 0


def test_cancel_is_version_scoped_and_dates_are_checked(owner, report, approver, second, monkeypatch):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    assert setup(owner, report, approver, due_on=yesterday).status_code == 400
    assert setup(owner, report, approver, approver).status_code == 400
    assert setup(owner, report, owner).status_code == 400
    active = setup(owner, report, approver, second, due_on=date.today().isoformat()).json

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return date.today() + timedelta(days=1)

    monkeypatch.setattr(approval, "date", Tomorrow)
    monkeypatch.setattr(storage, "date", Tomorrow)
    assert read(owner, report)["approval"]["stages"][0]["overdue"] is True
    assert owner.client.get("/api/reports").json[0]["approval_overdue"] is True
    assert not read(owner, report)["approval"]["stages"][1]["overdue"]
    cancelled = route(owner, active, "cancel")
    assert cancelled.status_code == 200 and cancelled.json["approval"]["status"] == "cancelled"
    assert cancelled.json["decision"] == "pending" and cancelled.json["assignee_id"] is None
    assert approver.client.get(url(report)).status_code == 404
    assert setup(owner, cancelled.json, approver).status_code == 409
    assert assign(owner, cancelled.json, second.id).status_code == 409
