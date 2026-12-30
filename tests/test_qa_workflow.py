"""Согласование и обсуждение в независимых сеансах на временной базе."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from test_approval import accept_findings, read, route, second, setup
from test_sharing import admin, app, approver, assign, decisions, owner, report, url


def inbox(account):
    response = account.client.get("/api/notifications")
    assert response.status_code == 200
    return response.json


def in_parallel(left, right):
    start = Barrier(2, timeout=10)

    def request(action):
        start.wait()
        return action().status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        return tuple(pool.map(request, (left, right)))


def test_direct_assignment_notifies_reviewer_once(owner, report, approver):
    assigned = assign(owner, report, approver.id)
    assert assigned.status_code == 200
    assert assign(owner, report, approver.id).status_code == 409
    notices = inbox(approver)
    assert notices["unread"] == 1
    assert notices["items"][0]["event"] == "delegated"
    assert notices["items"][0]["report_id"] == report["id"]
    revoked = assign(owner, assigned.json, None)
    assert revoked.status_code == 200
    assert inbox(approver)["total"] == 0
    assert assign(owner, revoked.json, approver.id).status_code == 200
    current, = inbox(approver)["items"]
    assert not current["read"] and current["id"] != notices["items"][0]["id"]


@pytest.mark.parametrize(("decision", "event"), [("return", "returned"), ("forward", "forward")])
def test_direct_decision_notifies_owner_once(owner, report, approver, decision, event):
    assigned = assign(owner, report, approver.id).json
    checked = accept_findings(approver, assigned)
    assert inbox(owner)["total"] == 0
    body = dict(decisions(checked), decision=decision)
    assert approver.client.patch(url(report), json=body).status_code == 200
    assert approver.client.patch(url(report), json=body).status_code == 403
    assert [row["event"] for row in inbox(owner)["items"]] == [event]


def test_reassigned_stage_has_only_one_current_notice(owner, report, approver, second):
    active = setup(owner, report, approver).json
    first, = inbox(approver)["items"]
    moved = route(owner, active, "reassign", assignee_id=second.id).json
    assert inbox(approver)["total"] == 0
    restored = route(owner, moved, "reassign", assignee_id=approver.id)
    assert restored.status_code == 200
    assert inbox(second)["total"] == 0
    notices = inbox(approver)
    assert notices["unread"] == notices["total"] == 1
    current, = notices["items"]
    assert current["event"] == "assigned" and current["id"] != first["id"]
    stale = approver.client.post("/api/notifications/read", json={"id": first["id"]})
    assert stale.status_code == 404
    assert inbox(approver)["unread"] == 1


def test_switch_from_direct_to_route_keeps_comment_and_current_notice(owner, report, approver):
    direct = assign(owner, report, approver.id).json
    response = owner.client.post(url(report) + "/comments", json={"line": 0, "text": "Проверьте сроки"})
    assert response.status_code == 201
    revoked = assign(owner, direct, None).json
    assert setup(owner, revoked, approver).status_code == 200
    events = inbox(approver)
    assert events["unread"] == events["total"] == 2
    assert {row["event"] for row in events["items"]} == {"comment", "assigned"}
    marked = approver.client.post("/api/notifications/read", json={"id": None})
    assert marked.json["unread"] == 0 and marked.json["total"] == 2


def test_approval_without_comment_does_not_repeat_old_reason_for_return(owner, report, approver):
    checked = accept_findings(owner, report)
    previous = dict(decisions(checked), decision="return", comment="Вернуть на доработку")
    returned = owner.client.patch(url(report), json=previous).json
    reopened = owner.client.patch(url(report), json=dict(decisions(returned), comment=previous["comment"])).json
    active = setup(owner, reopened, approver).json
    assert route(approver, active, "approve", comment="").status_code == 200
    final = read(owner, report)
    assert final["decision"] == "forward"
    assert final["approval"]["stages"][0]["comment"] == ""
    assert final["comment"] == ""
    assert owner.client.get(url(report) + "/export/json").json["comment"] == ""
    assert [row["event"] for row in inbox(owner)["items"]] == ["approved"]


def test_close_discussion_and_reply_cannot_overwrite_each_other(owner, report, approver):
    path = url(report) + "/comments"
    assert assign(owner, report, approver.id).status_code == 200
    thread, = owner.client.post(path, json={"line": 0, "text": "Срок проверен?"}).json["threads"]
    close, reply = in_parallel(
        lambda: owner.client.patch(path + "/" + thread["id"], json={
            "revision": thread["revision"], "resolved": True,
        }),
        lambda: approver.client.post(path, json={"thread_id": thread["id"], "text": "Да"}),
    )
    assert (close, reply) in {(200, 409), (409, 201)}
    current, = owner.client.get(path).json["threads"]
    assert current["revision"] == thread["revision"] + 1
    assert current["resolved"] == (close == 200)
    assert len(current["posts"]) == (2 if reply == 201 else 1)
    assert inbox(owner)["unread"] == (1 if reply == 201 else 0)


def test_approval_and_cancellation_have_one_winner(owner, report, approver):
    active = setup(owner, report, approver).json
    checked = accept_findings(approver, active)
    cancel, approve = in_parallel(
        lambda: route(owner, checked, "cancel"),
        lambda: route(approver, checked, "approve", comment="Срок проверен"),
    )
    assert (cancel, approve) in {(200, 404), (409, 200)}
    final = read(owner, report)
    assert final["revision"] == checked["revision"] + 1
    assert final["assignee_id"] is None and inbox(approver)["total"] == 0
    stage, = final["approval"]["stages"]
    assert stage["status"] == final["approval"]["status"]
    if approve == 200:
        assert stage["status"] == "approved" and final["decision"] == "forward"
        assert final["comment"] == stage["comment"] == "Срок проверен"
        assert [row["event"] for row in inbox(owner)["items"]] == ["approved"]
    else:
        assert stage["status"] == "cancelled" and final["decision"] == "pending"
        assert final["comment"] == checked["comment"]
        assert inbox(owner)["total"] == 0


def test_route_discussions_remain_with_the_original_version(owner, report, approver, second):
    path = url(report)
    active = setup(owner, report, approver, second).json
    thread, = approver.client.post(path + "/comments", json={
        "line": 0, "text": "Проверьте срок оплаты.",
    }).json["threads"]
    checked = accept_findings(approver, active)
    assert route(approver, checked, "approve").status_code == 200
    current = read(second, report)
    reply = {"thread_id": thread["id"], "text": "Нужны уточнения"}
    assert approver.client.post(path + "/comments", json=reply).status_code == 404
    assert second.client.post(path + "/comments", json=reply).status_code == 201
    assert route(second, current, "return", comment="Уточните оплату").status_code == 200
    assert owner.client.post(path + "/comments", json=reply).status_code == 409
    assert second.client.get(path + "/activity").status_code == 404
    activity = owner.client.get(path + "/activity").json
    assert [row["actor"] for row in activity[:3]] == [second.name, second.name, approver.name]

    payload = {"mode": "rules", "inputs": report["inputs"], "parent_id": report["id"]}
    child = owner.client.post("/api/reports", json=payload)
    assert child.status_code == 201
    assert owner.client.post("/api/reports", json=payload).status_code == 409
    assert child.json["version"] == 2 and child.json["decision"] == "pending"
    assert owner.client.get(url(child.json) + "/comments").json["threads"] == []
    assert read(owner, report)["next_id"] == child.json["id"]
    assert owner.client.get(path + "/activity").json == activity
    history = owner.client.get(path + "/comments").json
    assert not history["can_write"] and not history["threads"][0]["can_resolve"]
    assert [p["name"] for p in history["threads"][0]["posts"]] == [approver.name, second.name]
    notices = inbox(owner)["items"]
    assert [row["event"] for row in notices] == ["returned", "comment", "advanced", "comment"]
    assert all(row["report_id"] == report["id"] for row in notices)
