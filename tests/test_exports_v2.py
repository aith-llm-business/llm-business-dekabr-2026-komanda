"""Публичный проект протокола содержит только выбранную сотрудником редакцию."""
from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfReader

from review import documents
from review.server import create_app


@pytest.fixture
def prepared(tmp_path):
    app = create_app(tmp_path / "test.sqlite3")
    app.config["TESTING"] = True
    client = app.test_client()
    client.post("/api/auth/register", json={
        "name":"Тестовый сотрудник", "email":"test@demo.local", "password":"TestUser-2468"})
    data = client.get("/api/examples").get_json()[0]
    snapshot = client.post("/api/reports", json={"inputs": data, "mode":"rules"}).get_json()
    assert len(snapshot["findings"]) == 3
    return client, snapshot


@pytest.mark.parametrize("fmt", ["pdf","docx"])
def test_protocol_includes_only_accepted_and_no_internal_notes(prepared, fmt):
    client, report = prepared
    base = "/api/reports/" + report["id"]
    url = base + "/export/protocol-" + fmt
    def read():
        result = client.get(url)
        assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
        assert result.headers["Content-Disposition"].endswith("." + fmt)
        return " ".join(documents.extract_text("p." + fmt, result.data).split())
    assert "Пока нет принятых предложений" in read()
    changes = [dict(code=row["code"], status=status, note="Внутренняя запись",
                    edited_suggestion="Согласовать оплату после подписания акта." if status=="accepted" else "Исключить")
               for row, status in zip(report["findings"], ["accepted", "pending", "dismissed"])]
    result = client.patch(base, json=dict(revision=1, comment="Только внутри отдела",
                                           decision="pending", findings=changes))
    assert result.status_code == 200
    text = read()
    assert "Согласовать оплату после подписания акта." in text
    assert "15 календарных дней" in text
    for private in ["Внутренняя запись", "Только внутри отдела", "Исключить",
                    "Регламент", report["findings"][0]["suggestion"]]:
        assert private not in text
    assert client.get(base + "/export/protocol-json").status_code == 404
    assert client.get(base).get_json()["inputs"] == report["inputs"]
    client.post("/api/auth/logout",json={})
    assert client.get(url).status_code == 401


def test_long_protocol_splits_tables_and_keeps_last_line(prepared):
    _, report = prepared
    for item in report["findings"]:
        item.update(status="accepted", edited_suggestion="Требуется согласование. " * 150 + "Конец правки.")
    pdf = PdfReader(BytesIO(documents.make_pdf(report, protocol=True)))
    assert len(pdf.pages) >= 3
    text = " ".join(" ".join(page.extract_text() for page in pdf.pages).split())
    assert text.count("Конец правки.") == 3
    docx = Document(BytesIO(documents.make_docx(report, protocol=True)))
    assert len(docx.tables[0].rows) == 4
    assert docx.tables[0].cell(3,2).text.endswith("Конец правки.")


def test_trace_has_only_inputs(prepared):
    _, report = prepared
    assert len(report["retrieval"]) == 6
    for hits in report["retrieval"].values():
        for hit in hits:
            source = report["inputs"][hit["source"]]
            if isinstance(source, dict):
                assert hit["text"] in {str(n) for n in source.values()}
            else:
                assert hit["text"] in source
