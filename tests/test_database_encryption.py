"""Проверки работы SQLCipher на изолированных вымышленных данных."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from review import database, server


def legacy(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA user_version=9")
        db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("INSERT INTO users VALUES (42,'Демонстрационная запись')")
        db.execute("CREATE INDEX test_name ON users(name)")


def test_cipher_wal_and_profile_reopen(tmp_path):
    path = tmp_path / "Данные.sqlite3"
    app = server.create_app(path)
    client = app.test_client()
    marker = "database-fixture@example.test"
    with closing(database.connect(path)) as hold:
        assert hold.execute("PRAGMA temp_store").fetchone() == (2,)
        assert hold.execute("PRAGMA secure_delete").fetchone() == (1,)
        assert hold.execute("PRAGMA cipher_provider").fetchone()
        assert client.post("/api/auth/register", json={
            "name": "Пользователь", "email": marker, "password": "Synthetic-Test-991"
        }).status_code == 201
        assert Path(str(path)+"-wal").stat().st_size > 0
        for file in tmp_path.iterdir():
            assert marker.encode() not in file.read_bytes()
    assert not path.read_bytes().startswith(database.HEADER)
    with closing(sqlite3.connect(path)) as plain, pytest.raises(sqlite3.DatabaseError):
        plain.execute("SELECT * FROM sqlite_master")
    with closing(database.connect(path)) as db:
        assert db.execute("SELECT email FROM users").fetchone() == (marker,)
        assert db.execute("PRAGMA cipher_integrity_check").fetchall() == []


def test_migration_creates_verified_encrypted_snapshot(tmp_path):
    path = tmp_path / "copy.sqlite3"
    legacy(path)
    database.initialize(path)
    database.initialize(path)
    backups = list(tmp_path.glob("recovery-*/copy.sqlite3"))
    assert len(backups) == 1
    for target in [path, *backups]:
        assert not target.read_bytes().startswith(database.HEADER)
        assert database.key_path(target).exists()
        with closing(database.connect(target)) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (9,)
            assert db.execute("SELECT * FROM users").fetchone() == (42, "Демонстрационная запись")
            assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


@pytest.mark.parametrize("reason", ["missing_key", "bad_profile", "missing_db", "empty_db"])
def test_never_silently_replace_unavailable_files(tmp_path, reason):
    path = tmp_path / "test.sqlite3"
    database.initialize(path)
    key = database.key_path(path)
    if reason == "missing_key":
        key.unlink()
    elif reason == "bad_profile":
        key.write_bytes(b"invalid-profile")
    elif reason == "missing_db":
        path.unlink()
    else:
        path.write_bytes(b"")
    state = {f.name: f.read_bytes() for f in tmp_path.iterdir()}
    with pytest.raises(database.StorageError):
        database.initialize(path)
    assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == state


def test_no_key_at_runtime_yields_sanitized_error(tmp_path):
    path = tmp_path / "example.sqlite3"
    app = server.create_app(path)
    database.key_path(path).unlink()
    response = app.test_client().get("/api/auth/session")
    assert response.status_code == 503
    assert path.name not in response.json["error"]
    assert not database.key_path(path).exists()


def test_refuse_unknown_file(tmp_path):
    path = tmp_path / "unknown.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE other(id)")
    before = path.read_bytes()
    with pytest.raises(database.StorageError):
        database.initialize(path)
    assert path.read_bytes() == before
    assert not database.key_path(path).exists()


def test_interrupted_install_keeps_readable_source(tmp_path, monkeypatch):
    path = tmp_path / "local.sqlite3"
    legacy(path)
    def deny(*args):
        raise PermissionError
    with monkeypatch.context() as patch:
        patch.setattr(database.os, "replace", deny)
        with pytest.raises(database.StorageError):
            database.initialize(path)
    assert not database.key_path(path).exists()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT id FROM users").fetchone() == (42,)
    database.initialize(path)


def test_parallel_first_launch(tmp_path):
    path = tmp_path / "parallel.sqlite3"
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(database.initialize, [path]*3))
    with closing(database.connect(path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def test_restricted_creation_acl(tmp_path):
    import win32security as ws
    path = tmp_path / "acl.sqlite3"
    database.initialize(path)
    for file in [path, database.key_path(path)]:
        acl = ws.GetNamedSecurityInfo(str(file), ws.SE_FILE_OBJECT, ws.DACL_SECURITY_INFORMATION).GetSecurityDescriptorDacl()
        assert acl.GetAceCount() == 2
        assert all(not acl.GetAce(i)[0][1] & 16 for i in range(2))
