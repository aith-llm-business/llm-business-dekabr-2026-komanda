"""Перенос зашифрованного хранилища. Все данные вымышлены."""

from contextlib import closing
from secrets import token_urlsafe

import pytest

from review import accounts, backup, database
from review.server import create_app


def test_portable_encrypted_round_trip(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    source = tmp_path / "исходная база.sqlite3"
    archive = tmp_path / "копия #1.svb"
    restored = tmp_path / "новая база.sqlite3"
    password = token_urlsafe(27) + " 'Ж"
    login = {"email": "reviewer@example.test", "password": token_urlsafe(24)}
    client = create_app(source).test_client()
    assert client.post("/api/auth/register", json=dict(login, name="Тестовый сотрудник")).status_code == 201
    assert client.patch("/api/account/season", json={"enabled": False}).status_code == 200
    cookie = client.get_cookie(accounts.COOKIE, path="/api")
    inputs = client.get("/api/examples").json[0]
    report = client.post("/api/reports", json={"mode": "rules", "inputs": inputs}).json
    assert "id" in report
    with closing(database.connect(source)) as db:
        db.execute("PRAGMA user_version=11")
    backup.transfer("export", source, archive, password)
    assert not database.key_path(archive).exists()
    contents = archive.read_bytes()
    assert not contents.startswith(database.HEADER)
    assert password.encode() not in contents and login["email"].encode() not in contents
    assert client.get("/api/reports").status_code == 200
    # Теперь исходная база и её ключ недоступны на прежних путях.
    database.key_path(source).rename(tmp_path / "old.dpapi")
    source.rename(tmp_path / "old.db")
    with pytest.raises(backup.BackupError):
        backup.transfer("restore", archive, restored, token_urlsafe(24))
    assert not restored.exists() and not database.key_path(restored).exists()
    assert archive.read_bytes() == contents
    backup.transfer("restore", archive, restored, password)
    assert database.key_path(restored).read_bytes() != (tmp_path / "old.dpapi").read_bytes()
    with closing(database.connect(restored)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (11,)
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone() == (0,)
    fresh = create_app(restored).test_client()
    fresh.set_cookie(accounts.COOKIE, cookie.value, path=cookie.path)
    assert fresh.get("/api/reports").status_code == 401
    assert fresh.post("/api/auth/login", json=login).json["user"]["season_enabled"] is False
    assert fresh.get("/api/reports/" + report["id"]).json["inputs"] == inputs
    assert archive.read_bytes() == contents
    assert password not in "".join(capsys.readouterr())


@pytest.mark.parametrize("suffix", ["", ".dpapi", "-wal", "-shm", "-journal"])
def test_no_overwrites_even_for_side_files(tmp_path, suffix):
    source = tmp_path / "archive"
    source.touch()
    target = tmp_path / "new"
    occupied = tmp_path / ("new" + suffix)
    occupied.write_bytes(b"occupied")
    for action in ("restore", "export"):
        with pytest.raises(backup.BackupError, match="новое имя"):
            backup.transfer(action, source, target, token_urlsafe(24))
        assert occupied.read_bytes() == b"occupied"


def test_rejects_plain_input_and_missing_key(tmp_path):
    path = tmp_path / "test.sqlite3"
    path.write_bytes(database.HEADER + bytes(4096 - len(database.HEADER)))
    for action in ("restore", "export"):
        with pytest.raises(backup.BackupError):
            backup.transfer(action, path, tmp_path / "copy", token_urlsafe(24))
        assert set(tmp_path.iterdir()) == {path}


def test_only_confirmed_interactive_password(monkeypatch):
    monkeypatch.setattr(backup.sys.stdin, "isatty", lambda: False)
    with pytest.raises(backup.BackupError):
        backup._ask()
    monkeypatch.setattr(backup.sys.stdin, "isatty", lambda: True)
    attempts = iter(["", token_urlsafe(24), token_urlsafe(24)])
    monkeypatch.setattr(backup.getpass, "getpass", lambda prompt: next(attempts))
    with pytest.raises(backup.BackupError, match="16"):
        backup._ask()
    with pytest.raises(backup.BackupError, match="не совпадают"):
        backup._ask()
