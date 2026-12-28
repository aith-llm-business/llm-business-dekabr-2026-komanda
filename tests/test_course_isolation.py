"""Независимые базы и проверка разрешённых документов без сети и рабочих данных."""

from copy import deepcopy
import http.client
import json
from secrets import token_urlsafe
from unittest.mock import Mock

import pytest

import run
from review import accounts, backup, database, disputa, run_modes, server


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    monkeypatch.setattr(disputa, "_session_key", "test-token")
    transport = Mock(side_effect=AssertionError("Внешние запросы запрещены"))
    monkeypatch.setattr(http.client, "HTTPSConnection", transport)
    for name, relative in (("WORK_DB", "reviews.sqlite3"),
                           ("DEMO_DB", "demo/rehearsal.sqlite3"),
                           ("COURSE_DB", "course/experiments.sqlite3")):
        for module in (run, run_modes):
            monkeypatch.setattr(module, name, tmp_path / relative)
    return transport


def register(client):
    credentials = {"email": "test@example.test", "password": token_urlsafe(15)}
    response = client.post("/api/auth/register", json=dict(credentials, name="Сотрудник"))
    assert response.status_code == 201
    return credentials, response.json["user"]


def test_cli_keeps_course_separate(tmp_path, monkeypatch):
    course = run.parse_args(["--course"])
    assert course.port == 18751 and course.db == tmp_path / "course" / "experiments.sqlite3"
    assert run.parse_args(["--course", "--stop"]).port == course.port
    assert run.parse_args(["--stop", "--port", "18751"]).port == course.port
    for args in (["--course", "--demo"], ["--course", "--db", str(run.WORK_DB)],
                 ["--course", "--db", str(run.DEMO_DB)], ["--course", "--port", "18741"],
                 ["--port", "18751"], ["--demo", "--port", "18751"],
                 ["--db", str(course.db)], ["--demo", "--db", str(course.db)]):
        with pytest.raises(SystemExit):
            run.parse_args(args)
    monkeypatch.setattr(run.sys, "stdin", Mock(isatty=lambda: False))
    monkeypatch.setattr(run.getpass, "getpass", Mock(side_effect=AssertionError("Скрытый ввод недоступен")))
    with pytest.raises(SystemExit):
        run._course_key()
    assert not list(tmp_path.iterdir())


def test_independent_credentials_sessions_backups_and_restart():
    work = server.create_app()
    work_client = work.test_client()
    work_login, owner = register(work_client)
    work_cookie = work_client.get_cookie(accounts.COOKIE, path="/api")
    app = server.create_app(allow_course=True)
    client = app.test_client()
    client.set_cookie(accounts.COOKIE, work_cookie.value, path="/api")
    assert client.get("/api/auth/session").json == {"first": True, "user": None}
    assert client.get("/api/disputa").status_code == 401
    assert client.post("/api/auth/login", json=work_login).status_code == 401
    credentials, experimenter = register(client)
    assert experimenter["id"] != owner["id"]
    assert client.get_cookie(accounts.COOKIE, path="/api").value == work_cookie.value
    token = client.get_cookie(run_modes.COURSE_COOKIE, path="/api").value
    work_client.set_cookie(run_modes.COURSE_COOKIE, token, path="/api")
    assert work_client.get("/api/auth/session").json["user"] == owner
    assert work_client.get("/api/disputa").json["configured"] is False
    assert work.extensions["reports"].path == run.WORK_DB
    assert app.extensions["reports"].path == run.COURSE_DB
    assert work.extensions["automatic_backups"].root != app.extensions["automatic_backups"].root
    assert database.key_path(run.WORK_DB).read_bytes() != database.key_path(run.COURSE_DB).read_bytes()
    assert not run.COURSE_DB.read_bytes().startswith(database.HEADER)
    assert not run.DEMO_DB.exists()

    reopened = server.create_app(allow_course=True, closed_registration=True).test_client()
    reopened.set_cookie(run_modes.COURSE_COOKIE, token, path="/api")
    assert reopened.get("/api/disputa").status_code == 401
    assert reopened.post("/api/auth/login", json=credentials).status_code == 200
    assert reopened.get("/api/disputa").json["configured"]
    assert work_client.get("/api/auth/session").json["user"] == owner


def test_cross_mode_open_rejected_even_for_renamed_backups(tmp_path):
    with pytest.raises(database.StorageError):
        server.create_app(run.WORK_DB, allow_course=True)
    with pytest.raises(database.StorageError):
        server.create_app(run.DEMO_DB, allow_course=True)
    with pytest.raises(database.StorageError):
        server.create_app(run.COURSE_DB)
    assert not list(tmp_path.iterdir())
    for course in (True, False):
        app = server.create_app(allow_course=course)
        register(app.test_client())
        copy = tmp_path / f"snapshot-{course}.sqlite3"
        backup.copy_local(app.extensions["reports"].path, copy)
        with pytest.raises(database.StorageError):
            server.create_app(copy, allow_course=not course)
        assert not server.create_app(copy, allow_course=course).test_client().get("/api/auth/session").json["first"]


def test_never_migrate_legacy_file_or_adopt_link_in_course_mode(tmp_path):
    path = tmp_path / "old.sqlite3"
    raw = database.HEADER + b"test"
    path.write_bytes(raw)
    with pytest.raises(database.StorageError):
        server.create_app(path, allow_course=True)
    assert path.read_bytes() == raw and not database.key_path(path).exists()
    app = server.create_app()
    client = app.test_client()
    _, user = register(client)
    link = tmp_path / "alias.sqlite3"
    link.hardlink_to(run.WORK_DB)
    database.key_path(link).hardlink_to(database.key_path(run.WORK_DB))
    with pytest.raises(database.StorageError):
        server.create_app(link, allow_course=True)
    assert client.get("/api/auth/session").json["user"] == user


@pytest.fixture
def client():
    client = server.create_app(allow_course=True).test_client()
    register(client)
    return client


def payload(inputs):
    return {"inputs": inputs, "mode": "disputa", "consent": True, "model": disputa.MODELS[0]}


def test_only_pinned_inputs_reach_transport(client, offline):
    inputs = client.get("/api/examples").json
    info = client.get("/api/disputa").json
    assert len(inputs) == 3 and info["examples"] == inputs
    offline.side_effect = None
    response = offline.return_value.getresponse.return_value
    response.status = 200
    indices = dict.fromkeys(disputa.FIELDS, 0)
    indices.update(amount=6, payment=7)
    response.read.return_value = json.dumps({
        "choices": [{"message": {"content": json.dumps(indices)}, "finish_reason": "stop"}]
    }).encode()
    for index, sample in enumerate(inputs):
        result = client.post("/api/reports", json=payload(sample))
        assert result.status_code == 201 and result.json["mode"] == "disputa"
        request = offline.return_value.request
        assert request.call_count == index + 1
        body = json.loads(request.call_args.kwargs["body"])
        outgoing = json.loads(body["messages"][1]["content"])
        assert outgoing and all(row["text"] in sample["contract"] for row in outgoing)
        assert result.json["hints"]["amount"] == outgoing[5]["text"]
        assert result.json["hints"]["payment"] == outgoing[6]["text"]
    assert len(client.get("/api/reports").json) == 3
    assert offline.call_count == 3


def test_server_rejects_all_edits_before_invoking_adapter(client, monkeypatch, offline):
    sample = client.get("/api/examples").json[0]
    call = Mock(side_effect=AssertionError("Изменённый документ дошёл до адаптера"))
    with monkeypatch.context() as patch:
        patch.setattr(disputa, "extract", call)
        for field in ("contract", "title", "template", "policy", *sample["deal"]):
            data = deepcopy(sample)
            if field in data["deal"]:
                data["deal"][field] += 1
            else:
                data[field] += " "
            response = client.post("/api/reports", json=payload(data))
            assert response.status_code == 400
            assert response.json["error"] == disputa.EXAMPLES_ONLY
    assert client.get("/api/reports").json == []
    call.assert_not_called()
    for data in ({**sample, "contract": sample["contract"] + " Вымышленный текст."},
                 {**sample, "deal": {**sample["deal"], "amount": float(sample["deal"]["amount"])}},
                 {**sample, "extra": "неизвестное поле"}):
        with pytest.raises(RuntimeError, match="неизменённый пример"):
            disputa.extract(data)
    offline.assert_not_called()


def test_changed_file_after_open_cannot_be_submitted(client, tmp_path, monkeypatch, offline):
    sample = client.get("/api/disputa").json["examples"][0]
    name = disputa.approved_name(sample)
    folder = tmp_path / "samples"
    folder.mkdir()
    monkeypatch.setattr(disputa, "EXAMPLES", folder)
    (folder / "extra.json").write_text(json.dumps(sample), encoding="utf-8")
    (folder / name).write_text(json.dumps(sample, sort_keys=True), encoding="utf-8")
    assert disputa.approved_examples() == [sample]
    modified = {**sample, "title": sample["title"] + " (копия)"}
    for contents in (json.dumps(modified), "{}", "{", '{"title":"x",' + json.dumps(sample)[1:]):
        (folder / name).write_text(contents, encoding="utf-8")
        assert client.get("/api/disputa").json["examples"] == []
        assert client.get("/api/examples").status_code == 503
        for data in (sample, modified):
            assert client.post("/api/reports", json=payload(data)).status_code == 400
            with pytest.raises(RuntimeError, match="неизменённый пример"):
                disputa.extract(data)
        with pytest.raises(RuntimeError, match="неизменённый пример"):
            disputa._request(name, disputa.MODELS[0], "test-token")
    assert client.get("/api/reports").json == []
    offline.assert_not_called()
