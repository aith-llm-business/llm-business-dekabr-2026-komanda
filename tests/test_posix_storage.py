"""SQLCipher на macOS и Linux. Вместо личной связки используем временный ключ в памяти."""

from contextlib import closing
from secrets import token_urlsafe
import stat
import sys

import pytest

from review import auto_backup, backup, database
from review.server import create_app

pytestmark = pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="Проверка POSIX")


@pytest.fixture(autouse=True)
def keyring(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    from review import posix_keys

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    state = {"key": Fernet.generate_key()}

    def master(create):
        if state["key"] is None:
            raise OSError("Имитируем недоступность системной связки")
        return state["key"]

    monkeypatch.setattr(posix_keys, "_master", master)
    return state


@pytest.fixture
def registered(tmp_path):
    source = tmp_path / "Договоры № 1.sqlite3"
    client = create_app(source).test_client()
    credentials = {"email": "review@example.test", "password": token_urlsafe(24)}
    response = client.post("/api/auth/register", json=dict(credentials, name="Сотрудник"))
    assert response.status_code == 201
    return source, credentials


def check_snapshot(path, credentials):
    assert not path.read_bytes().startswith(database.HEADER)
    assert credentials["email"].encode() not in path.read_bytes()
    key = database.key_path(path)
    assert key.suffix == ".keyring"
    for file in path, key:
        assert stat.S_IMODE(file.stat().st_mode) == 0o600
    with closing(database.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone() == (0,)
        assert db.execute("SELECT email FROM users").fetchall() == [(credentials["email"],)]
        assert db.execute("PRAGMA cipher_integrity_check").fetchall() == []


def test_automatic_snapshot_and_restore_in_same_profile(tmp_path, registered):
    source, credentials = registered
    service = auto_backup.AutomaticBackups(source)
    service.configure(True)
    service.run_due()
    service.run_due()
    assert service.status()["state"] == "ready" and service.status()["copies"] == 1
    folder = service._snapshots()[0][1]
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    snapshot = folder / auto_backup.FILE_NAME
    check_snapshot(snapshot, credentials)
    restored = tmp_path / "восстановленная.sqlite3"
    backup.transfer("restore-local", snapshot, restored)
    check_snapshot(restored, credentials)
    with closing(database.connect(source)) as db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone() == (1,)
    assert create_app(restored).test_client().post("/api/auth/login", json=credentials).status_code == 200


def test_portable_copy_recovers_on_a_different_profile(tmp_path, keyring, registered):
    from cryptography.fernet import Fernet

    source, credentials = registered
    original = source.read_bytes(), database.key_path(source).read_bytes()
    archive = tmp_path / "Перенос #1.svb"
    password = token_urlsafe(30)
    backup.transfer("export", source, archive, password)
    assert not database.key_path(archive).exists()
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert credentials["email"].encode() not in archive.read_bytes()
    keyring["key"] = Fernet.generate_key()
    with pytest.raises(database.StorageError):
        database.initialize(source)
    assert (source.read_bytes(), database.key_path(source).read_bytes()) == original
    restored = tmp_path / "другой профиль.sqlite3"
    with pytest.raises(backup.BackupError):
        backup.transfer("restore", archive, restored, token_urlsafe(30))
    assert not restored.exists() and not database.key_path(restored).exists()
    backup.transfer("restore", archive, restored, password)
    check_snapshot(restored, credentials)
    assert create_app(restored).test_client().post("/api/auth/login", json=credentials).status_code == 200


def test_locked_keyring_does_not_create_or_replace_database(tmp_path, keyring):
    existing = tmp_path / "existing.sqlite3"
    new = tmp_path / "new.sqlite3"
    database.initialize(existing)
    original = existing.read_bytes(), database.key_path(existing).read_bytes()
    keyring["key"] = None
    for path in existing, new:
        with pytest.raises(database.StorageError) as error:
            database.initialize(path)
        assert "Имитируем" not in str(error.value)
    assert not new.exists() and not database.key_path(new).exists()
    assert (existing.read_bytes(), database.key_path(existing).read_bytes()) == original
    assert not list(tmp_path.glob(".sverka-*"))


@pytest.mark.parametrize("target", ["db", "key"])
@pytest.mark.parametrize("change", ["symlink", "hardlink", "permissions"])
def test_rejects_non_private_store(tmp_path, target, change):
    path = tmp_path / "original.sqlite3"
    database.initialize(path)
    entry = path if target == "db" else database.key_path(path)
    contents = entry.read_bytes()
    other = tmp_path / "другая папка"
    if change == "symlink":
        entry.rename(other)
        entry.symlink_to(other)
    elif change == "hardlink":
        other.hardlink_to(entry)
    else:
        entry.chmod(0o644)
    with pytest.raises(database.StorageError):
        database.initialize(path)
    assert entry.read_bytes() == contents


def test_windows_key_is_not_replaced(tmp_path):
    path = tmp_path / "из Windows.sqlite3"
    companion = path.with_suffix(".sqlite3.dpapi")
    companion.write_bytes(b"synthetic-dpapi-placeholder")
    with pytest.raises(database.StorageError, match="Windows"):
        database.initialize(path)
    assert companion.read_bytes() == b"synthetic-dpapi-placeholder"
    assert not path.exists() and not database.key_path(path).exists()
