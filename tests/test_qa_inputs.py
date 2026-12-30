"""Сохранность ввода, источники ответов и отображение исходного договора."""
import json
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace

import pytest

from review import assistant, policies, server


def test_local_answer_cites_only_verified_source(monkeypatch):
    def hit(location, text):
        return SimpleNamespace(source="contract", location=location, text=text)

    rows = [hit("п. 3.2", "Заказчик перечисляет расхождения в одном письме."),
            hit("п. 2.2", "Срок оплаты услуг составляет 25 календарных дней.")]
    monkeypatch.setattr(assistant.Retriever, "search_many", lambda *args: [rows])
    monkeypatch.setattr(assistant.llm, "available", lambda: True)
    monkeypatch.setattr(assistant.llm, "explain", lambda *args: {
        "source": 2, "answer": "Срок оплаты услуг составляет 25 календарных дней."})
    inputs = json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_bytes())
    report = {"inputs": inputs, "findings": []}
    reply = assistant.answer(report, "В какой срок оплачивают услуги?")
    assert reply["method"] == "local"
    assert [s["location"] for s in reply["sources"]] == ["п. 2.2"]
    monkeypatch.setattr(assistant.llm, "available", lambda: False)
    search = assistant.answer(report, "В какой срок оплачивают услуги?")
    assert search["method"] == "search"
    assert len(search["sources"]) == 2


def test_preview_highlights_quote_across_pdf_line_breaks():
    from PIL import Image, ImageChops
    from review.documents import extract_text
    from review.preview import _excerpt, render

    folder = Path(__file__).parents[1] / "Тестовые документы"
    pdf, = folder.glob("*/M11/01 *.pdf")
    raw = pdf.read_bytes()
    text = extract_text(pdf.name, raw)
    quote = text[text.index("4.1. Стороны"):text.index("4.2. Материалы")].strip()
    assert "\n" in quote
    assert _excerpt(quote).endswith("партнёрам Исполнителя.")

    def page(quotes):
        response = render({"page": 1, "quotes": [_excerpt(q) for q in quotes]}, raw)
        return Image.open(BytesIO(response.split(b"\n", 1)[1])).convert("RGB")

    plain = page([])
    highlighted = page([quote])
    diff = ImageChops.difference(plain, highlighted)
    assert diff.getbbox() is not None
    assert ImageChops.difference(highlighted, page([quote[:100]])).getbbox() is not None
    assert ImageChops.difference(plain, page(["Несуществующий пункт"])).getbbox() is None


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(policies, "today", lambda: "2027-01-10")
    app = server.create_app(tmp_path / "inputs.sqlite3")
    app.config["TESTING"] = True
    editor = app.test_client()
    user = {"name": "Editor", "email": "editor@example.test", "password": token_urlsafe(16)}
    assert editor.post("/api/auth/register", json=user).status_code == 201
    return editor


@pytest.mark.parametrize("primary", [True, False])
def test_restore_link_after_detach_and_autosave(client, primary):
    values = client.get("/api/examples").json[0]
    parent = client.post("/api/reports", json={"inputs": values, "mode": "rules"}).json
    initial = {"inputs": values, "parent_id": parent["id"]}
    if primary:
        path = "/api/draft"
        row = client.put(path, json={**initial, "revision": 0}).json
    else:
        row = client.post("/api/drafts", json=initial).json
        path = "/api/drafts/" + row["id"]

    detached = client.put(path, json={**initial, "revision": row["revision"], "parent_id": None})
    assert detached.status_code == 200 and detached.json["parent_id"] is None
    revision = detached.json["revision"]
    submit = {**initial, "mode": "rules", "draft_revision": revision}
    if not primary:
        submit["draft_id"] = row["id"]
    # Перед отправкой необходимо сохранить восстановленную связь.
    assert client.post("/api/reports", json=submit).status_code == 409
    restored = client.put(path, json={**initial, "revision": revision})
    assert restored.status_code == 200, restored.json
    assert restored.json["parent_id"] == parent["id"]
    assert restored.json["revision"] == revision + 1
    assert client.put(path, json={**initial, "revision": revision}).status_code == 409
    report = client.post("/api/reports", json={**submit, "draft_revision": revision + 1})
    assert report.status_code == 201
    assert report.json["version"] == 2 and report.json["parent_id"] == parent["id"]


def test_correction_after_rejected_sum_and_import(client):
    values = client.get("/api/examples").json[0]
    first = client.post("/api/drafts", json={"inputs": values, "parent_id": None}).json
    path = "/api/drafts/" + first["id"]
    body = {"revision": first["revision"], "parent_id": None}
    edited = {**values, "deal": {**values["deal"], "amount": "10.1"}}
    assert client.put(path, json={**body, "inputs": edited}).status_code == 400
    assert client.get(path).json == first
    multiple = [(BytesIO(b"First"), "first.txt"), (BytesIO(b"Second"), "second.txt")]
    assert client.post("/api/import", data={"file": multiple}).status_code == 400
    assert client.get(path).json == first
    text = "Договор оказания услуг\n1. Услуги оказываются в течение месяца."
    imported = client.post("/api/import", data={"file": (BytesIO(text.encode()), "Договор.txt")})
    assert imported.status_code == 200 and imported.json["text"] == text
    edited["contract"] = imported.json["text"]
    edited["deal"]["amount"] = "10"
    assert client.put(path, json={**body, "inputs": edited}).status_code == 200
    assert client.get(path).json["inputs"] == edited


def test_planned_document_replacement_preserves_active_version(client, monkeypatch):
    initial = {"kind": "policy", "title": "Порядок", "text": "Первая редакция"}
    item = client.post("/api/library", json=initial).json
    path = f"/api/library/{item['id']}/editions"
    planned = {"revision": 1, "title": "Порядок II", "text": "Вторая редакция", "effective": "2027-01-15"}
    assert client.post(path, json=planned).status_code == 201
    later = {**planned, "revision": 2, "text": "Итоговая редакция", "effective": "2027-01-16"}
    assert client.post(path, json=later).status_code == 409
    assert len(client.get(path).json) == 2
    assert client.post(path, json={**later, "effective": planned["effective"]}).status_code == 201
    assert client.get("/api/library").json == [item]
    monkeypatch.setattr(policies, "today", lambda: planned["effective"])
    assert client.get("/api/library").json[0]["text"] == later["text"]
    assert [row["state"] for row in client.get(path).json] == ["active", "archived", "archived"]
