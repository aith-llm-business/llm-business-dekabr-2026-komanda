"""Проверка принятия и отклонения изменений по структуре WordprocessingML."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import json

import pytest
from docx import Document
from docx.oxml.ns import qn
from lxml import etree

from review import amendments, documents, engine, server


@pytest.fixture
def sample():
    data = json.loads((Path(__file__).parents[1] / "examples/01-discrepancies.json").read_bytes())
    findings = engine.analyze(data)
    for item in findings:
        item.update(status="accepted", edited_suggestion="", note="Только внутри отдела")
    return dict(inputs=data, findings=findings, comment="Служебное решение")


def _parts(raw):
    with ZipFile(BytesIO(raw)) as archive:
        assert archive.testzip() is None
        return {part: etree.fromstring(archive.read("word/" + part + ".xml"))
                for part in ("document", "settings", "comments") if f"word/{part}.xml" in archive.namelist()}


def _text(root, accept):
    def include(node):
        if node.tag not in (qn("w:t"), qn("w:delText")):
            return False
        return node.getparent().getparent().tag != qn("w:del" if accept else "w:ins")
    return "\n".join("".join(t.text or "" for t in p.iter() if include(t)) for p in root.iter(qn("w:p")))


def _by_code(items):
    return {f["code"]: f for f in items}


def test_word_document_review_without_rewriting_original(sample):
    snap = deepcopy(sample)
    raw = amendments.tracked_docx(sample)
    assert sample == snap
    parts = _parts(raw)
    root = parts["document"]
    assert parts["settings"].find(qn("w:trackRevisions")) is not None
    ids = []
    for kind in ("ins", "del"):
        nodes = list(root.iter(qn("w:" + kind)))
        assert len(nodes) == 2
        for change in nodes:
            assert change.get(qn("w:author")) == "Сверка"
            assert change.get(qn("w:date")).endswith("Z")
            ids.append(change.get(qn("w:id")))
    assert len(set(ids)) == 4
    old = sample["inputs"]["contract"]
    assert _text(root, False) == old
    revised = _text(root, True)
    assert "2.2. Срок оплаты услуг составляет 30 календарных дней со дня подписания акта." in revised
    assert "2.3. Изменение цены допускается только по письменному соглашению сторон." in revised
    assert "15 календарных дней" not in revised
    request = _by_code(sample["findings"])["act"]["suggestion"]
    assert request not in revised
    doc = Document(BytesIO(raw))
    assert len(doc.comments) == 1 and request in doc.comments.get(0).text
    assert len(list(root.iter(qn("w:commentReference")))) == 1
    assert not any(phrase in "".join(node.itertext()) for node in parts.values()
                   for phrase in ("Только внутри отдела", "Служебное решение", "Регламент", "Параметры сделки"))
    with pytest.raises(ValueError, match="Примите или отклоните"):
        documents.extract_text("проект.docx", raw)


def test_draft_replacement_does_not_duplicate_number_or_leak_notes(sample):
    payment, change, act = sample["findings"]
    payment["edited_suggestion"] = "2.2. Оплата производится в течение 30 дней после подписания акта."
    change.update(status="dismissed", edited_suggestion="Исключённое предложение")
    act.update(status="pending", edited_suggestion="Отложенное предложение")
    parts = _parts(amendments.tracked_docx(sample))
    text = _text(parts["document"], True)
    assert payment["edited_suggestion"] in text and "2.2. 2.2." not in text
    assert change["quote"] in text and "comments" not in parts
    assert not any(term in text for term in ("Отложенное", "Исключённое", "Только внутри", "Служебное"))


@pytest.mark.parametrize("reason", ["instruction", "clarify", "duplicate", "line", "renumber", "same", "compound", "exception"])
def test_ambiguous_proposal_goes_to_comment(sample, reason):
    f = sample["findings"][0]
    sample["findings"] = [f]
    if reason == "instruction":
        f["edited_suggestion"] = "Проверьте срок и укажите дату подписания."
    if reason == "clarify":
        f["severity"] = "clarify"
    if reason == "duplicate":
        sample["inputs"]["contract"] += "\n" + f["quote"]
    if reason == "line":
        f["quote"] = f["quote"][:-1]
    if reason == "renumber":
        f["edited_suggestion"] = "3.2. " + f["suggestion"]
    if reason == "same":
        sample["findings"].append({**f, "code":"other", "status":"pending"})
    if reason in ("compound", "exception"):
        new = f["quote"] + " Важное обязательство остаётся в силе." if reason == "compound" else (
            f["quote"][:-1] + ", если результат принят без замечаний."
        )
        sample["inputs"]["contract"] = sample["inputs"]["contract"].replace(f["quote"], new)
        f["quote"] = new
    parts = _parts(amendments.tracked_docx(sample))
    assert list(parts["document"].iter(qn("w:ins"))) == []
    assert list(parts["document"].iter(qn("w:del"))) == []
    assert _text(parts["document"], True) == sample["inputs"]["contract"]
    assert (f["edited_suggestion"] or f["suggestion"]) in "".join(parts["comments"].itertext())


@pytest.mark.parametrize("new,expected", [
    ("15 календарных дней после приёмки результата", "unchanged"),
    ("20 календарных дней после подписания акта", "partial"),
    ("30 календарных дней после приёмки результата", "partial"),
    ("30 календарных дней после подписания акта", "applied"),
    ("30 рабочих дней после подписания акта", "check"),
    ("45 календарных дней после подписания акта", "check"),
])
def test_numeric_progress_depends_on_actual_clause(sample, new, expected):
    cur = deepcopy(sample["inputs"])
    cur["contract"] = cur["contract"].replace("15 календарных дней после приёмки результата", new)
    changes = _by_code(amendments.follow_up(sample, dict(inputs=cur, findings=engine.analyze(cur))))
    assert changes["payment"]["status"] == expected
    assert changes["payment"]["after"] in cur["contract"] and new in changes["payment"]["after"]
    assert changes["price_change"]["status"] == "unchanged"


def test_relocation_and_missing_proof(sample):
    cur = deepcopy(sample["inputs"])
    payment, change, act = sample["findings"]
    payment["status"] = "dismissed"
    cur["contract"] = cur["contract"].replace(change["quote"], "6.7. " + change["suggestion"])
    cur["contract"] += "\n7.1. " + act["suggestion"]
    next_report = dict(inputs=cur, findings=[])
    changes = _by_code(amendments.follow_up(sample, next_report))
    assert set(changes) == {"act","price_change"}
    assert changes["price_change"]["location"] == "п. 6.7"
    assert changes["act"]["location"] == "п. 7.1"
    assert all(f["status"]=="applied" for f in changes.values())
    cur["policy"] += "\nУсловия согласовываются отдельно."
    assert all(f["status"]=="check" for f in amendments.follow_up(sample, next_report))
    next_report["inputs"] = sample["inputs"]
    assert all(f["status"]=="unchanged" for f in amendments.follow_up(sample, next_report))


def test_api_is_scoped_to_authorized_users_and_version(tmp_path, sample):
    app = server.create_app(tmp_path / "workspace.db")
    client = app.test_client()
    registration = dict(name="Сотрудник",email="example@test.local",password="Example-321!")
    assert client.post("/api/auth/register",json=registration).status_code == 201
    data = sample["inputs"]
    first = client.post("/api/reports",json=dict(mode="rules",inputs=data)).json
    path = "/api/reports/"+first["id"]
    link = path + "/export/changes-docx"
    assert client.get(link).status_code == 400
    changes = [dict(code=f["code"], status="accepted", note="Личное", edited_suggestion="") for f in first["findings"]]
    report = client.patch(path, json=dict(revision=1, findings=changes, decision="return", comment="")).json
    response = client.get(link)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Disposition"].endswith(".docx")
    assert len(list(_parts(response.data)["document"].iter(qn("w:ins")))) == 2
    assert report == client.get(path).json
    new = deepcopy(data)
    new["contract"] = data["contract"].replace("15 календарных дней", "20 календарных дней")
    second = client.post("/api/reports",json=dict(mode="rules",inputs=new,parent_id=first["id"])).json
    comparison = "/api/reports/"+second["id"]+"/comparison"
    assert _by_code(client.get(comparison).json["amendments"])["payment"]["status"]=="partial"
    other = app.test_client()
    assert other.get(link).status_code == 401
    assert other.post("/api/auth/register",json={**registration, "email":"second@test.local"}).status_code == 201
    assert other.get(link).status_code == other.get(comparison).status_code == 404
