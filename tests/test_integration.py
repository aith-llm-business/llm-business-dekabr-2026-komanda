"""Сквозные проверки интерфейсов. Внешняя сеть не используется."""
from collections import Counter
from unittest.mock import Mock

import pytest

from review import disputa, llm
from review.server import create_app
from run import parse_args, seed, ROOT


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    monkeypatch.setattr(disputa, "_request", Mock(side_effect=AssertionError("Доступ к API запрещён в тестах")))
    return create_app(tmp_path / "reviews.sqlite3", allow_course=True)


@pytest.fixture
def client(app):
    client = app.test_client()
    assert client.post("/api/auth/register", json={
        "name":"Учебная запись", "email":"test@example.com", "password":"Synthetic-1234"
    }).status_code == 201
    return client


@pytest.fixture
def remote(client):
    return {"inputs": client.get("/api/examples").get_json()[0], "mode": "disputa",
            "model": "disputa-standard", "consent": True}


def test_demo_defaults_keep_work_database_and_port_separate(tmp_path):
    normal = parse_args([])
    assert normal.db is None and normal.port == 18741
    rehearsal = parse_args(["--demo"])
    assert rehearsal.db == ROOT / "instance" / "demo" / "rehearsal.sqlite3"
    assert rehearsal.port == 18771 and not rehearsal.course
    assert parse_args(["--demo", "--stop"]).port == rehearsal.port
    separate = tmp_path / "demo.sqlite3"
    custom = parse_args(["--demo", "--db", str(separate), "--port", "19181"])
    assert custom.db == separate and custom.port == 19181
    with pytest.raises(SystemExit):
        parse_args(["--demo", "--db", str(ROOT / "instance" / "reviews.sqlite3")])


def test_seed_exactly_once_and_local(app, monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)
    infer = Mock(side_effect=AssertionError("Демонстрационный пример должен открываться без запуска модели"))
    monkeypatch.setattr(llm, "extract", infer)
    seed(app)
    seed(app)
    client = app.test_client()
    assert client.get("/api/reports").status_code == 401
    assert client.post("/api/auth/register", json={
        "name":"Сотрудник", "email":"tester@example.com", "password":"Synthetic-1234"
    }).status_code == 201
    seed(app)
    rows = client.get("/api/reports").get_json()
    assert len(rows) == 1 and rows[0]["count"] == 3 and rows[0]["mode"] == "rules"
    infer.assert_not_called()
    assert client.get("/api/status").headers["X-Sverka"] == "1"


def test_course_requires_key_and_consent(client, remote, monkeypatch):
    info = client.get("/api/disputa").get_json()
    assert info == {"configured": False, "models": list(disputa.MODELS)}
    assert client.post("/api/reports", json=remote).status_code == 400
    monkeypatch.setenv("DISPUTA_API_KEY", "FAKE-SESSION-TOKEN")
    for patch in ({"consent": False}, {"consent": 1}, {"consent": "да"},
                  {"model": "unknown"}, {"mode": "llm"}, {"mode": "rules"},
                  {"inputs": dict(remote["inputs"], contract="А" * 12001)}):
        assert client.post("/api/reports", json={**remote, **patch}).status_code == 400
    remote.pop("consent")
    assert client.post("/api/reports", json=remote).status_code == 400
    assert client.get("/api/reports").get_json() == []
    disputa._request.assert_not_called()


def test_course_single_call_and_usage(client, remote, monkeypatch):
    monkeypatch.setenv("DISPUTA_API_KEY", "FAKE-SESSION-TOKEN")
    hint = {"amount": remote["inputs"]["contract"].splitlines()[9]}
    usage = {"prompt_tokens": 560, "completion_tokens": 46}
    call = Mock(return_value=(hint, usage))
    monkeypatch.setattr(disputa, "extract", call)
    response = client.post("/api/reports", json=remote)
    assert response.status_code == 201
    report = response.get_json()
    assert report["mode"] == "disputa" and report["usage"] == usage
    assert report["requested_model"] == remote["model"]
    for fmt in ("json", "pdf", "docx"):
        export = client.get(f"/api/reports/{report['id']}/export/{fmt}")
        assert export.status_code == 200 and b"FAKE-SESSION-TOKEN" not in export.data
    assert b"FAKE-SESSION-TOKEN" not in client.get("/api/disputa").data
    call.assert_called_once_with(remote["inputs"], remote["model"])


def test_course_falls_back_without_retry(client, remote, monkeypatch):
    monkeypatch.setenv("DISPUTA_API_KEY", "FAKE-SESSION-TOKEN")
    call = Mock(side_effect=RuntimeError("Исчерпан лимит."))
    monkeypatch.setattr(disputa, "extract", call)
    result = client.post("/api/reports", json=remote).get_json()
    assert result["mode"] == "fallback" and "лимит" in result["warning"]
    assert result["hints"] == {} and len(result["findings"]) == 3
    assert call.call_count == 1


def test_replay_does_not_send_labels_to_engine(client):
    assert client.get("/api/evaluation?set=unknown").status_code == 400
    assert client.get("/api/evaluation?set=challenge").get_json()["total"] == 16
    cases = client.get("/api/evaluation/examples").get_json()
    assert all(set(c) == {"id", "title", "split", "data"} for c in cases)
    assert all("expected" not in c["data"] for c in cases)
    counts = Counter(c["split"] for c in cases)
    assert counts["dev"] == 10 and counts["test"] == 30 and counts["challenge"] == 16
    for case in cases:
        answer = client.post("/api/reports", json={"inputs": case["data"], "mode": "rules"})
        assert answer.status_code == 201, case["id"]
        assert answer.get_json()["inputs"]["title"] == case["data"]["title"].strip()


@pytest.mark.parametrize("output", [None, {}, [1], [True] * 6, [-7] * 6, [0] * 6, [4.5] * 6, [999] * 6])
def test_llm_rejects_non_indices(output):
    with pytest.raises(RuntimeError):
        llm._select(["п. 2.1. Стоимость услуг"], output)


@pytest.mark.parametrize("diagnostic", ["HTTP 401", "DISPUTA_API_KEY"])
def test_failed_external_check_gives_actionable_feedback_without_diagnostics(client, remote, monkeypatch, diagnostic):
    monkeypatch.setenv("DISPUTA_API_KEY", "FAKE-SESSION-TOKEN")
    error = disputa.ProviderError("Нет доступа к Disputa. Обратитесь к администратору.", diagnostic)
    monkeypatch.setattr(disputa, "extract", Mock(side_effect=error))
    report = client.post("/api/reports", json=remote).get_json()
    assert report["mode"] == "fallback"
    assert "Нет доступа" in report["warning"] and "по правилам без ИИ" in report["warning"]
    assert diagnostic not in report["warning"]
