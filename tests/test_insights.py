"""Аналитика по своим снимкам и разбор обратной связи без реквизитов договора."""
from datetime import datetime, timedelta
import json

import pytest
from werkzeug.exceptions import BadRequest

from review import approval, insights
from test_approval import accept_findings, read, route, setup
from test_sharing import admin, app, approver, decisions, owner, report, url


def metrics(account, query=""):
    result = account.client.get("/api/insights" + query)
    assert result.status_code == 200
    return result.json


def dismiss(account, source, reason="false_positive"):
    body = decisions(source)
    body["findings"][0].update(status="dismissed", note="согласовано-запись-811", feedback=reason)
    response = account.client.patch(url(source), json=body)
    assert response.status_code == 200, response.json
    return response.json


def payload(source):
    return {"report_id": source["id"], "revision": source["revision"], "code": source["findings"][0]["code"]}


def test_empty_summary_has_no_fake_zeros(app, admin):
    assert app.test_client().get("/api/insights").status_code == 401
    data = metrics(admin)
    assert not data["count"] and not data["topics"] and not data["stages"]
    assert data["decision"] == {"mean": None, "p50": None, "p95": None, "n": 0}
    assert data["calculation"]["mean"] is None
    assert data["approval"]["p95"] is None
    for query in ("?days=8", "?days=", "?scope=other", "?days=-1"):
        assert admin.client.get("/api/insights" + query).status_code == 400


@pytest.mark.parametrize("reason", insights.REASONS)
def test_feedback_survives_old_clients_and_clears_on_reconsideration(reason):
    original = {"status": "pending", "code": "amount", "edited_suggestion": "", "note": ""}
    change = dict(original, status="dismissed", note="Подтверждено.", feedback=reason)
    insights.validate_change(change)
    insights.apply_feedback(original, change)
    assert original["feedback"] == reason
    change.pop("feedback")
    insights.apply_feedback(original, change)
    assert original["feedback"] == reason
    insights.apply_feedback(original, dict(change, status="accepted"))
    assert "feedback" not in original


@pytest.mark.parametrize("bad", [None, "", 42, False, [], {"x": 1}, "Другое", "unclassified"])
def test_accept_only_known_feedback_for_dismissal(bad):
    change = dict(status="dismissed", code="act", note="Проверено", edited_suggestion="")
    with pytest.raises(BadRequest):
        insights.validate_change(dict(change, feedback=bad))
    with pytest.raises(BadRequest):
        insights.validate_change(dict(change, feedback="other", status="accepted"))
    with pytest.raises(BadRequest):
        insights.validate_change(dict(change, feedback="other", risk="low"))


def test_team_aggregates_hide_docs_and_examples_are_owner_only(admin, owner, report, approver):
    current = dismiss(owner, report)
    assert owner.client.get("/api/insights?scope=team").status_code == 403
    assert approver.client.get("/api/insights?scope=team").status_code == 403
    assert metrics(admin)["count"] == metrics(approver)["count"] == 0
    data = metrics(owner)
    assert data["cases"]["pending"] == data["count"] == data["findings"]["dismissed"] == 1
    assert data["reasons"] == [{"label": "Ложное срабатывание", "count": 1}]
    assert data["calculation"]["p95"] == report["duration_ms"]
    assert len(data["candidates"]) == 1
    assert data["candidates"][0]["reason"] == "false_positive"
    assert sum(row["count"] for row in data["topics"]) == len(report["findings"])
    request = payload(current)
    export = dict(request, confirmed=True, outcome="no_issue")
    team = metrics(admin, "?scope=team")
    assert team["findings"] == data["findings"] and team["topics"] == data["topics"]
    assert team["candidates"] == []
    for value in (owner.id, report["id"], current["title"], current["findings"][0]["note"]):
        assert value not in json.dumps(team, ensure_ascii=False)
    for account in (approver, admin):
        assert account.client.post("/api/insights/review", json=request).status_code == 404
        assert account.client.post("/api/insights/example", json=export).status_code == 404
    assert owner.client.post("/api/insights/review", json=request).json["note"] == current["findings"][0]["note"]
    for change in ({"confirmed": False}, {"confirmed": 1}, {"outcome": "wrong"}, {"note": "Скрытый текст"}):
        assert owner.client.post("/api/insights/example", json={**export, **change}).status_code == 400
    result = owner.client.post("/api/insights/example", json=export)
    assert result.status_code == 200
    assert set(result.json) == {"тема", "тип", "риск", "причина", "ожидаемое_поведение"}
    assert result.json["ожидаемое_поведение"] == insights.ACTIONS["no_issue"]
    for value in (owner.id, current["created_at"], report["id"], current["title"], current["findings"][0]["note"]):
        assert value not in result.text
    assert read(owner, report) == current
    body = decisions(current)
    body["findings"][0].update(status="pending", note="")
    restored = owner.client.patch(url(current), json=body)
    assert restored.status_code == 200
    assert "feedback" not in restored.json["findings"][0]
    assert metrics(owner)["reasons"] == []
    assert owner.client.post("/api/insights/example", json=export).status_code == 409
    assert owner.client.post("/api/insights/review", json=payload(restored.json)).status_code == 409


def test_risk_correction_requires_a_different_level(owner, report):
    current = dismiss(owner, report, "wrong_risk")
    request = payload(current)
    options = owner.client.post("/api/insights/review", json=request).json["options"]
    old = current["findings"][0]["risk"]
    assert set(options) == {"high", "medium", "low"} - {old}
    for risk in ("no_issue", old):
        invalid = dict(request, confirmed=True, outcome=risk)
        assert owner.client.post("/api/insights/example", json=invalid).status_code == 400


def test_decision_time_and_rolling_window(monkeypatch, owner, report):
    start = datetime.fromisoformat(report["created_at"])
    now = start + timedelta(seconds=42)
    monkeypatch.setattr(insights, "_now", lambda: now)
    body = decisions(report)
    for finding in body["findings"]:
        finding["status"] = "accepted"
    body.update(decision="return")
    result = owner.client.patch(url(report), json=body)
    assert result.status_code == 200
    assert result.json["decided_at"] == now.isoformat()
    now += timedelta(days=8)
    assert metrics(owner, "?days=7")["count"] == 0
    data = metrics(owner, "?days=30")
    assert data["decision"]["mean"] == data["decision"]["p95"] == 42000
    assert data["cases"]["returned"] == 1
    assert data["findings"]["accepted"] == len(report["findings"])
    renewed = owner.client.patch(url(report), json=decisions(result.json))
    assert renewed.status_code == 200
    assert "decided_at" not in renewed.json
    assert metrics(owner)["decision"]["n"] == 0
    assert metrics(owner)["cases"]["returned"] == 0


def test_stage_durations_are_sequential_and_use_no_names(monkeypatch, owner, report, approver, admin):
    start = datetime.fromisoformat(report["created_at"])
    now = start + timedelta(seconds=5)
    monkeypatch.setattr(insights, "_now", lambda: now)
    monkeypatch.setattr(approval, "_stamp", lambda: now.isoformat())
    due = (now.astimezone().date()+timedelta(days=1)).isoformat()
    active = setup(owner, report, approver, admin, due_on=due)
    assert active.status_code == 200
    assert metrics(approver)["count"] == 0
    current = accept_findings(approver, active.json)
    now += timedelta(seconds=12)
    assert route(approver, current, "approve").status_code == 200
    now += timedelta(days=2)
    progress = metrics(owner)
    assert progress["routes"]["active"] == 1
    first, second = progress["stages"]
    assert first["duration"]["p50"] == 12000
    assert second["longest_open"] == 2*86400000
    assert second["overdue"] == second["active"] == 1
    assert progress["decision"]["n"] == progress["approval"]["n"] == 0
    assert route(admin, read(admin, report), "return", comment="Заменить акт").status_code == 200
    final = metrics(owner)
    assert final["routes"]["returned"] == final["cases"]["returned"] == 1
    assert final["stages"][1]["duration"]["p50"] == 2*86400000
    assert final["stages"][1]["returned"] == 1
    assert final["stages"][1]["overdue"] == 0
    assert final["approval"]["p50"] == 2*86400000 + 12000
    assert final["decision"]["p50"] == 2*86400000 + 17000


def test_preceding_snapshot_is_not_an_open_review(owner, report):
    body = dict(inputs=report["inputs"], mode="rules", parent_id=report["id"])
    assert owner.client.post("/api/reports", json=body).status_code == 201
    data = metrics(owner)
    assert data["count"] == 2
    assert data["cases"]["pending"] == data["cases"]["superseded"] == 1


def test_auto_fallback_without_remote_or_model(app, monkeypatch, owner, report):
    from review import automatic

    def fake(data):
        return [], {}, "fallback", "Резерв", {"automatic": {"route": "fallback"}}

    monkeypatch.setattr(automatic, "check", fake)
    result = owner.client.post("/api/reports", json={"inputs": report["inputs"], "mode": "auto"})
    assert result.status_code == 201
    data = metrics(owner)
    assert data["automatic"]["total"] == data["automatic"]["fallback"] == 1
    assert {row["mode"]: row["count"] for row in data["modes"]} == {"rules": 1, "fallback": 1}


def test_duration_summary_and_legacy_marks():
    assert insights._summary([3, 5, 1, 7]) == {"mean": 4, "p50": 4, "p95": 7, "n": 4}
    assert insights._summary(list(range(1, 101)))["p95"] == 95
    assert insights._instant("неизвестно") is None
    assert insights._instant("2001-02-03") is None
    assert insights._instant(None) is None
    assert insights._reason({}) == "unclassified"
