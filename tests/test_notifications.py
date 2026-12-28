"""Входящие уведомления в независимых сеансах на временной базе."""
from datetime import date, timedelta
from secrets import token_urlsafe

import pytest

from review import notifications, server


@pytest.fixture
def team(tmp_path):
    app = server.create_app(tmp_path / "inbox.sqlite3")
    app.config["TESTING"] = True

    def register(name):
        client = app.test_client()
        result = client.post("/api/auth/register", json={
            "name": name, "email": name.lower()+"@example.test", "password": token_urlsafe(16)
        })
        assert result.status_code == 201
        return client, result.json["user"]["id"]

    admin, _ = register("Admin")
    owner, owner_id = register("Owner")
    reviewers = [register("ReviewerOne"), register("ReviewerTwo")]
    for _, user_id in reviewers:
        response = admin.patch(f"/api/users/{user_id}", json={"role":"approver"})
        assert response.status_code == 200
    example = owner.get("/api/examples").json[0]
    example["title"] = "Тестовая проверка сроков"
    response = owner.post("/api/reports", json={"inputs":example,"mode":"rules"})
    assert response.status_code == 201
    report = response.json
    return app, admin, owner, owner_id, reviewers, report


def _inbox(client):
    response = client.get("/api/notifications")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json


def _start(owner, report, reviewers):
    response = owner.post(f"/api/reports/{report['id']}/approval", json={
        "revision":report["revision"],
        "stages":[{
            "title":f"Этап {i}", "assignee_id":user_id,"due_on":date.today().isoformat(),
        } for i, (_,user_id) in enumerate(reviewers,1)],
    })
    assert response.status_code == 200
    return response.json


def _mark(client, id_value):
    return client.post("/api/notifications/read", json={"id":id_value})


def test_stage_notifications_follow_current_report_access(team):
    app, admin, owner, _, reviewers, report = team
    first, second = [entry[0] for entry in reviewers]
    route = _start(owner,report,reviewers)
    assert app.test_client().get("/api/notifications").status_code == 401
    first_item = _inbox(first)["items"][0]
    assert first_item["event"] == "assigned" and first_item["title"] == report["title"]
    assert _inbox(first)["unread"] == 1
    assert _inbox(second)["total"] == _inbox(admin)["total"] == 0
    assert _mark(admin,first_item["id"]).status_code == 404
    assert _mark(first,first_item["id"]).json["items"][0]["read"]
    assert _mark(first,first_item["id"]).json["unread"] == 0

    url = f"/api/reports/{report['id']}"
    updated = first.patch(url, json={
        "revision":route["revision"],"decision":"pending","comment":"",
        "findings":[{"code":row["code"],"status":"accepted","note":"","edited_suggestion":""}
                    for row in route["findings"]],
    })
    assert updated.status_code == 200
    advancing = first.post(url+"/approval/action", json={
        "revision":updated.json["revision"],"action":"approve"
    })
    assert advancing.status_code == 200
    assert _inbox(first)["items"] == []
    assert _mark(first,first_item["id"]).status_code == 404
    assert _inbox(second)["items"][0]["event"] == "assigned"
    current = owner.get(url).json
    approving = second.post(url+"/approval/action",json={"revision":current["revision"],"action":"approve"})
    assert approving.status_code == 200
    assert _inbox(second)["total"] == 0
    assert [row["event"] for row in _inbox(owner)["items"]] == ["approved","advanced"]
    result = _mark(owner,None)
    assert result.status_code == 200 and result.json["unread"] == 0


def test_overdue_is_per_user_and_removed_after_cancellation(team, monkeypatch):
    app, admin, owner, owner_id, reviewers, report = team
    reviewer = reviewers[0][0]
    route = _start(owner,report,reviewers)

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return date.today()+timedelta(days=1)

    assert all(row["event"] != "overdue" for row in _inbox(reviewer)["items"])
    monkeypatch.setattr(notifications,"date",Tomorrow)
    item, event = _inbox(reviewer)["items"]
    assert item["event"] == "overdue" and item["stage"] == "Этап 1" and event["event"] == "assigned"
    assert _inbox(owner)["unread"] == 1 and _inbox(admin)["total"] == 0
    assert _mark(admin,item["id"]).status_code == 404
    assert _mark(reviewer,item["id"]).json["unread"] == 1
    assert _inbox(owner)["unread"] == 1

    with app.extensions["reports"].connect(write=True) as db:
        notifications.notify(db,owner_id,report["id"],"comment")
    assert {row["event"] for row in _inbox(owner)["items"]} == {"overdue","comment"}
    assert _mark(owner,None).json["unread"] == 0

    canceled = owner.post(f"/api/reports/{report['id']}/approval/action", json={
        "revision":route["revision"],"action":"cancel",
    })
    assert canceled.status_code == 200
    assert _mark(reviewer,item["id"]).status_code == 404
    assert [row["event"] for row in _inbox(owner)["items"]] == ["comment"]
    preview = owner.post("/api/retention/preview", json={"reports":[report["id"]],"drafts":[]})
    assert preview.status_code == 200
    deleted = owner.post("/api/retention/delete",json={"token":preview.json["token"]})
    assert deleted.status_code == 200
    assert _inbox(owner)["total"] == 0
    with app.extensions["reports"].connect() as db:
        assert db.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM notification_deadline_reads").fetchone()[0] == 0
