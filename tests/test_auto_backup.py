"""Автоматические снимки и восстановление на временном хранилище Windows."""

from contextlib import closing
from secrets import token_urlsafe
from threading import Event

import pytest

from review import accounts, auto_backup, backup, database
from review.server import create_app

API = "/api/admin/automatic-backups"


def register(app, email):
    client = app.test_client()
    credentials = {"email": email, "password": token_urlsafe(24)}
    assert client.post("/api/auth/register", json=dict(credentials, name="Тестовый сотрудник")).status_code == 201
    return client, credentials


@pytest.fixture
def local(tmp_path):
    source = tmp_path / "исходная база.sqlite3"
    app = create_app(source)
    service = app.extensions["automatic_backups"]
    admin, credentials = register(app, "owner@example.test")
    return app, service, admin, credentials


def test_opt_in_schedule_and_restoration(tmp_path, local, monkeypatch):
    _, service, admin, credentials = local
    start = 1_800_000_000
    monkeypatch.setattr(auto_backup, "time", lambda: start)
    assert admin.get(API).json == dict(enabled=False, state="disabled", copies=0, last_success=None)
    service.run_due()
    assert not service.root.exists()

    inputs = admin.get("/api/examples").json[0]
    report = admin.post("/api/reports", json={"mode": "rules", "inputs": inputs}).json
    cookie = admin.get_cookie(accounts.COOKIE, path="/api")
    assert admin.post(API, json={"enabled": True, "current_password": credentials["password"]}).status_code == 200
    assert admin.get(API).json["state"] == "pending"
    service.run_due()
    first_status = admin.get(API).json
    assert first_status["state"] == "ready" and first_status["copies"] == 1
    assert len(service._snapshots()) == 1
    _, folder = service._snapshots()[0]
    snapshot = folder / auto_backup.FILE_NAME
    assert database.key_path(snapshot).is_file()
    assert not snapshot.read_bytes().startswith(database.HEADER)
    assert credentials["email"].encode() not in snapshot.read_bytes()
    with closing(database.connect(snapshot)) as db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM reports").fetchone() == (1,)
    assert admin.get("/api/reports").status_code == 200

    # Повторный запуск в течение суток читает настройку и существующий снимок.
    restarted = auto_backup.AutomaticBackups(service.path)
    restarted.run_due()
    assert restarted.status() == first_status
    moved = tmp_path / "новая база.sqlite3"
    service.path.rename(tmp_path / "старая база.sqlite3")
    database.key_path(service.path).rename(tmp_path / "старый ключ.dpapi")
    backup.transfer("restore-local", snapshot, moved)
    recovered = create_app(moved).test_client()
    recovered.set_cookie(accounts.COOKIE, cookie.value, path=cookie.path)
    assert recovered.get("/api/reports").status_code == 401
    assert recovered.post("/api/auth/login", json=credentials).status_code == 200
    assert recovered.get("/api/reports/" + report["id"]).json["inputs"] == inputs
    assert database.key_path(moved).read_bytes() != database.key_path(snapshot).read_bytes()
    old = moved.read_bytes()
    with pytest.raises(backup.BackupError, match="новое имя"):
        backup.transfer("restore-local", snapshot, moved)
    assert moved.read_bytes() == old


def test_admin_only_password_and_retention(local, monkeypatch):
    app, service, admin, credentials = local
    employee, _ = register(app, "employee@example.test")
    assert app.test_client().get(API).status_code == 401
    assert employee.get(API).status_code == 403
    assert employee.post(API, json={"enabled": True, "current_password": credentials["password"]}).status_code == 403
    assert admin.post(API, json={"enabled": True, "current_password": "другой пароль"}).status_code == 400
    assert not service.root.exists()

    assert admin.post(API, json={"enabled": True, "current_password": credentials["password"]}).status_code == 200
    now = 1_800_000_000
    monkeypatch.setattr(auto_backup, "time", lambda: now)
    service.run_due()
    original_folder = service._snapshots()[0][1]
    unrelated = service.root / "архив пользователя"
    unrelated.mkdir()
    suspicious = service.root / ("snapshot-1800000001-" + "0" * 32)
    suspicious.mkdir()
    (suspicious / "документ.txt").write_text("Пример", encoding="utf-8")
    now += auto_backup.INTERVAL
    service.run_due()
    assert len(service._snapshots()) == 2

    assert admin.post(API, json={"enabled": False, "current_password": credentials["password"]}).json["enabled"] is False
    now += auto_backup.MAX_AGE
    service.run_due()
    assert service.status()["state"] == "disabled"
    assert not original_folder.exists() and service.status()["copies"] == 0
    assert unrelated.is_dir() and (suspicious / "документ.txt").read_text(encoding="utf-8") == "Пример"


def test_failed_backup_is_never_published(local, monkeypatch):
    _, service, _, _ = local
    service.configure(True)

    def simulate_failure(source, target):
        target.write_bytes(b"unfinished")
        raise OSError("Ошибка записи")

    monkeypatch.setattr(backup, "copy_local", simulate_failure)
    with pytest.raises(OSError):
        service.run_due()
    assert list(service.root.iterdir()) == [service.flag]


def test_worker_responds_to_enable_and_stops(local, monkeypatch):
    _, service, admin, credentials = local
    ready = Event()
    run_due = service.run_due

    def run_and_notify():
        run_due()
        if service.status()["state"] == "ready":
            ready.set()

    monkeypatch.setattr(service, "run_due", run_and_notify)
    service.start()
    try:
        assert admin.post(API, json={"enabled": True, "current_password": credentials["password"]}).status_code == 200
        assert ready.wait(timeout=10)
        assert service.status()["copies"] == 1
    finally:
        service.stop()
    assert not service._thread.is_alive()
