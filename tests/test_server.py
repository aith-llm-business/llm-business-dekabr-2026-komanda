import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
from zipfile import ZipFile

import pytest

from review import server



@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test" / "reviews.sqlite3"


@pytest.fixture
def client(db_path):
    app = server.create_app(db_path)
    app.config["TESTING"] = True
    client = app.test_client()
    result = client.post("/api/auth/register", json=USER)
    assert result.status_code == 201
    return client


USER = {"name":"Тестовый сотрудник", "email":"tester@example.com", "password":"TestUser-2468"}


def signin(client, base_url="http://localhost"):
    result = client.post("/api/auth/login", base_url=base_url,
                         json={k:USER[k] for k in ("email","password")})
    assert result.status_code == 200
    return client


@pytest.fixture
def payload(client):
    return {"inputs": client.get("/api/examples").get_json()[0], "mode": "rules"}


@pytest.fixture
def report(client, payload):
    response = client.post("/api/reports", json=payload)
    assert response.status_code == 201
    return response.get_json()


def decisions(report):
    return {
        "revision": report["revision"], "decision": report["decision"],
        "comment": report["comment"],
        "findings": [
            {key: item[key] for key in ("code", "status", "note", "edited_suggestion")}
            for item in report["findings"]
        ],
    }


def test_snapshot_survives_restart_and_lists_by_recency(client, payload, report, db_path):
    assert report["decision"] == "pending" and report["revision"] == 1
    assert report["inputs"] == payload["inputs"]
    assert {item["code"] for item in report["findings"]} == {"payment", "act", "price_change"}
    for item in report["findings"]:
        assert item["status"] == "pending"
        assert item["quote"] in report["inputs"]["contract"]
    examples = client.get("/api/examples").get_json()
    second = client.post("/api/reports", json={"inputs": examples[1], "mode": "rules"}).get_json()
    assert not second["findings"]
    second_path = f"/api/reports/{second['id']}"
    update = dict(decisions(second), decision="forward")
    assert client.patch(second_path, json=update).get_json()["decision"] == "forward"
    restarted = signin(server.create_app(db_path).test_client())
    summaries = restarted.get("/api/reports").get_json()
    assert [row["id"] for row in summaries] == [second["id"], report["id"]]
    assert summaries[0]["decision"] == "forward"
    assert summaries[1]["count"] == 3 and summaries[1]["reviewed"] == 0
    assert all("inputs" not in row for row in summaries)
    assert restarted.get(f"/api/reports/{report['id']}").get_json() == report


def test_human_decisions_reopen_and_concurrent_edit(client, report):
    url = f"/api/reports/{report['id']}"
    update = decisions(report)
    update["decision"] = "return"
    assert client.patch(url, json=update).status_code == 400
    for item in update["findings"]:
        item["status"] = "accepted"
    update["findings"][0].update(status="dismissed", note=" ")
    assert client.patch(url, json=update).status_code == 400
    update["findings"][0]["note"] = "Поступила новая редакция."
    update["findings"][1]["edited_suggestion"] = "Зафиксировать цену на весь срок."
    update["comment"] = "Направить ответственному сотруднику."
    saved = client.patch(url, json=update).get_json()
    assert saved["revision"] == 2 and saved["decision"] == "return"
    assert saved["findings"][1]["edited_suggestion"] == update["findings"][1]["edited_suggestion"]
    assert saved["findings"][1]["suggestion"] == report["findings"][1]["suggestion"]
    assert client.get("/api/reports").get_json()[0]["reviewed"] == 3
    assert client.patch(url, json=update).status_code == 409
    finalized = decisions(saved)
    assert client.patch(url, json=dict(finalized, decision="forward")).status_code == 409
    assert client.patch(url, json=dict(finalized, decision="pending", comment="")).status_code == 409
    assert client.get(url).get_json() == saved
    reopened = client.patch(url, json=dict(finalized, decision="pending")).get_json()
    assert reopened["revision"] == 3 and reopened["decision"] == "pending"


def test_atomic_update_cannot_lose_competing_decisions(report, db_path):
    app = server.create_app(db_path)
    ready = Barrier(2)
    url = "/api/reports/" + report["id"]

    def update(value):
        client = signin(app.test_client())
        data = decisions(client.get(url).get_json())
        data.update(comment=value)
        ready.wait(timeout=10)
        return client.patch(url, json=data).status_code

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(update, ["Правка первой вкладки", "Правка второй вкладки"]))
    assert sorted(results) == [200, 409]
    assert signin(app.test_client()).get(url).get_json()["revision"] == 2


@pytest.mark.parametrize("change", ["overwrite", "duplicate", "missing", "extra", "type", "status"])
def test_server_protects_machine_fields(client, report, change):
    update = decisions(report)
    row = update["findings"][0]
    if change == "overwrite":
        row["quote"] = "Подмена"
    elif change == "duplicate":
        update["findings"][1]["code"] = row["code"]
    elif change == "missing":
        update["findings"].pop()
    elif change == "extra":
        update["inputs"] = {}
    elif change == "type":
        row["note"] = []
    elif change == "status":
        row["status"] = "final"
    url = f"/api/reports/{report['id']}"
    assert client.patch(url, json=update).status_code == 400
    assert client.get(url).get_json() == report


def test_llm_hints_and_fallback(client, payload, monkeypatch):
    payload["mode"] = "llm"
    evidence = next(s for s in payload["inputs"]["contract"].splitlines() if s.startswith("2.2."))
    monkeypatch.setattr(server.llm, "available", lambda: True)
    monkeypatch.setattr(server.llm, "extract", lambda data: {"payment": evidence})
    assert client.get("/api/status").get_json() == {"model": True}
    hybrid = client.post("/api/reports", json=payload).get_json()
    assert hybrid["mode"] == "llm" and hybrid["hints"]["payment"] == evidence
    assert not hybrid["warning"]

    def fail(_data):
        raise RuntimeError("Модель недоступна.")

    monkeypatch.setattr(server.llm, "extract", fail)
    fallback = client.post("/api/reports", json=payload).get_json()
    assert fallback["mode"] == "fallback" and not fallback["hints"]
    assert "недоступна" in fallback["warning"]
    assert fallback["findings"] == hybrid["findings"]


def test_export_tracks_last_revision_and_excludes_other_formats(client, report):
    url = f"/api/reports/{report['id']}"
    update = dict(decisions(report), comment="Сверить новую редакцию")
    saved = client.patch(url, json=update).get_json()
    assert json.loads(client.get(url + "/export/json").data) == saved
    pdf = client.get(url + "/export/pdf")
    assert pdf.data.startswith(b"%PDF-") and "attachment" in pdf.headers["Content-Disposition"]
    assert pdf.headers["Cache-Control"] == "no-store"
    docx = client.get(url + "/export/docx")
    with ZipFile(BytesIO(docx.data)) as archive:
        assert "Сверить новую редакцию" in archive.read("word/document.xml").decode("utf-8")
    assert client.get(url + "/export/csv").status_code == 404
    assert client.get("/api/reports/missing").status_code == 404


def test_file_import_limits(client):
    post = lambda filename, raw: client.post("/api/import", data={"file": (BytesIO(raw), filename)})
    assert post("текст.txt", "Договор".encode()).get_json() == {"text": "Договор"}
    assert post("test.exe", b"test").status_code == 400
    assert post("broken.docx", b"text").status_code == 400
    assert post("test.txt", b"a" * (server.documents.MAX_BYTES + 1)).status_code == 413
    assert client.post("/api/import").status_code == 400


@pytest.mark.parametrize("key,value", [
    ("title", ""), ("contract", "   "), ("template", "1"), ("policy", []),
    ("contract", "а" * 500_001), ("contract", "текст\x00"), ("title", "\ud800"),
    ("payment_days", 0), ("amount", True), ("amount", 1.5), ("acceptance_days", 3651),
])
def test_invalid_inputs_not_saved(client, payload, key, value):
    data = payload["inputs"]
    if key in data:
        data[key] = value
    else:
        data["deal"][key] = value
    response = client.post("/api/reports", data=json.dumps(payload), content_type="application/json")
    assert response.status_code == 400 and response.get_json()["error"]
    assert client.get("/api/reports").get_json() == []


def test_rejects_nonlocal_hosts_origins_and_forged_cross_site_posts(client, payload):
    for kwargs in (
        {"headers": {"Origin": "https://example.org"}},
        {"headers": {"Origin": "null"}},
        {"headers": {"Host": "example.org"}},
        {"headers": {"Sec-Fetch-Site": "cross-site"}},
        {"environ_overrides": {"REMOTE_ADDR": "192.0.2.10"}},
    ):
        response = client.post("/api/reports", json=payload, **kwargs)
        assert response.status_code == 403
    assert client.get("/api/reports").get_json() == []
    signin(client, "http://127.0.0.1:5139")
    response = client.post("/api/reports", json=payload, base_url="http://127.0.0.1:5139",
                           headers={"Origin": "http://127.0.0.1:5139", "Sec-Fetch-Site": "same-origin"})
    assert response.status_code == 201


def test_static_and_evaluation_read_only(client, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DIST", tmp_path)
    assert client.get("/").status_code == 503
    (tmp_path / "index.html").write_text("<html>Сверка</html>", encoding="utf-8")
    assert client.get("/").headers["Cache-Control"] == "no-store"
    assert client.get("/assets/../index.html").status_code == 404
    result = tmp_path / "results.json"
    monkeypatch.setattr(server, "RESULTS", result)
    assert client.get("/api/evaluation").get_json() == {"methods": []}
    result.write_text('{"total":40}', encoding="utf-8")
    assert client.get("/api/evaluation").get_json() == {"total": 40}
