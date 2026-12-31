"""Файлы SQLCipher. Явное открытие существующего хранилища без создания пустой замены."""

import os
import secrets
import shutil
import stat
import sys
import tempfile
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import sqlcipher3 as sql

if os.name == "nt":
    from .windows_keys import KeyProtectionError, protect, unprotect
else:
    from .posix_keys import KeyProtectionError, lock, protect, unprotect

HEADER = b"SQLite format 3\0"
OPTIONAL_TABLES = {
    "knowledge_entries", "knowledge_readers",
    "named_drafts", "policy_versions", "library_versions", "retention_settings",
    "approval_routes", "approval_stages", "contract_comment_threads", "contract_comment_posts",
    "notifications", "notification_deadline_reads",
}
TABLES = {"reports", "users", "events", "sessions", "login_attempts", "drafts", "library"}


class StorageError(RuntimeError):
    """Диагностика запуска. Не включать содержимое файлов, ключи или строки SQL."""


def key_path(path: Path) -> Path:
    return Path(str(path) + (".dpapi" if os.name == "nt" else ".keyring"))


def _publish(source: Path, destination: Path):
    """Публикация нового файла в пределах одного тома без перезаписи назначения."""
    if os.name == "nt":
        source.rename(destination)
        return
    os.link(source, destination, follow_symlinks=False)
    source.unlink()


def _raw(key: bytes) -> str:
    if len(key) != 32:
        raise StorageError("Неподходящий размер ключа.")
    return "x'" + key.hex() + "'"


def _read_key(path):
    with key_path(path).open("rb") as stream:
        return unprotect(stream.read(16385))


def _private(path):
    """Закрываем доступ только к созданному объекту, права родительских папок сохраняем."""
    if os.name == "posix":
        info = path.lstat()
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise StorageError("Неподходящий тип файла хранилища.")
        os.chmod(path, 0o700 if stat.S_ISDIR(info.st_mode) else 0o600)
        return
    import ntsecuritycon
    import win32security as ws

    with win32security_token() as token:
        owner = ws.GetTokenInformation(token, ws.TokenUser)[0]
    acl = ws.ACL()
    for sid in (owner, ws.CreateWellKnownSid(ws.WinLocalSystemSid, None)):
        acl.AddAccessAllowedAce(ws.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, sid)
    ws.SetNamedSecurityInfo(str(path), ws.SE_FILE_OBJECT,
                            ws.DACL_SECURITY_INFORMATION | ws.PROTECTED_DACL_SECURITY_INFORMATION,
                            None, None, acl, None)


@contextmanager
def win32security_token():
    import win32api
    import win32con
    import win32security as ws

    token = ws.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        yield token
    finally:
        token.Close()


@contextmanager
def _initializing(path):
    # Два запуска на разных портах должны дождаться одной и той же миграции.
    if os.name == "posix":
        with lock(str(path.resolve())):
            yield
        return
    import win32event

    name = sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()
    mutex = win32event.CreateMutex(None, False, "Local\\Sverka-init-" + name)
    try:
        result = win32event.WaitForSingleObject(mutex, 30_000)
        if result not in (0, 0x80):
            raise StorageError("Хранилище уже открывается. Повторите запуск позже.")
        try:
            yield
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        mutex.Close()


def _open(path, key, timeout):
    db = sql.connect(path.absolute().as_uri() + "?mode=rw", timeout=timeout, uri=True)
    try:
        if not db.execute("PRAGMA cipher_version").fetchone():
            raise StorageError("Требуется SQLCipher.")
        if key is not None:
            db.set_key(_raw(key))
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return db
    except BaseException:
        db.close()
        raise


def connect(path: Path, timeout=8):
    path = Path(path)
    try:
        if os.name == "posix":
            for entry in path, key_path(path):
                info = entry.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077):
                    raise StorageError("Используйте личные файлы хранилища без ссылок и доступа других пользователей.")
        if path.stat().st_size < 4096:
            raise StorageError("Файл базы пуст или повреждён. Проверьте резервную копию.")
        return _open(path, _read_key(path), timeout)
    except KeyProtectionError as error:
        raise StorageError(str(error)) from None
    except (OSError, sql.Error):
        raise StorageError("База недоступна. Проверьте файл, его ключ и профиль пользователя.") from None


def _check(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise StorageError("Проверка структуры базы не пройдена.")
    if db.execute("PRAGMA cipher_integrity_check").fetchall():
        raise StorageError("Не пройдена проверка целостности шифрованных страниц.")


def _verify_copy(source, copy):
    _check(copy)
    schema = "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
    if source.execute(schema).fetchall() != copy.execute(schema).fetchall():
        raise StorageError("Схема после переноса отличается от исходной.")
    for name in TABLES | OPTIONAL_TABLES:
        if not source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
            continue
        # Читаем по строке в порядке исходных записей, без вывода данных в журнал.
        query = f'SELECT * FROM "{name}" ORDER BY rowid'
        left, right = source.execute(query), copy.execute(query)
        while True:
            row = left.fetchone()
            if row != right.fetchone():
                raise StorageError("Записи после переноса отличаются от исходных.")
            if row is None:
                break


def _clone(source, target):
    with source.open("rb") as src, target.open("xb") as dst:
        _private(target)
        shutil.copyfileobj(src, dst)
        dst.flush()
        os.fsync(dst.fileno())


def _convert(path, staged, key):
    # Открытый SQLite допустим только здесь. Сначала переносим все записи из WAL.
    with closing(_open(path, None, 5)) as old:
        tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables or not tables <= (TABLES | OPTIONAL_TABLES) or not tables.intersection({"reports","users"}):
            raise StorageError("Нераспознанная схема. Автоматический перенос остановлен.")
        if old.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')").fetchone():
            raise StorageError("Неожиданные объекты в старой базе. Перенос остановлен.")
        old.execute("PRAGMA locking_mode=EXCLUSIVE")
        if old.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise StorageError("Закройте другие программы, использующие базу.")
        old.execute("BEGIN EXCLUSIVE")
        old.commit()  # В режиме EXCLUSIVE блокировка сохраняется до закрытия.
        if old.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise StorageError("Исходное хранилище повреждено.")
        version = int(old.execute("PRAGMA user_version").fetchone()[0])
        old.execute("ATTACH DATABASE ? AS fresh KEY ?", (str(staged), _raw(key)))
        old.execute("SELECT sqlcipher_export('fresh')").fetchall()
        old.execute(f"PRAGMA fresh.user_version={version}")
        old.execute("DETACH DATABASE fresh")
        with closing(connect(staged)) as copy:
            _verify_copy(old, copy)
        # Отдельная проверенная зашифрованная копия до любых изменений схемы.
        folder = path.parent / ("recovery-" + uuid4().hex)
        folder.mkdir(mode=0o700)
        backup = folder / path.name
        _clone(staged, backup)
        _clone(key_path(staged), key_path(backup))
        with closing(connect(backup)) as check:
            _verify_copy(old, check)


def _install(path):
    existed = path.exists()
    if key_path(path).exists():
        # При недоступном ключе, подмене файла или отсутствии базы не создаём новую.
        with closing(connect(path)) as db:
            _check(db)
        return
    if existed:
        with path.open("rb") as src:
            if src.read(len(HEADER)) != HEADER:
                raise StorageError("Файл зашифрован или повреждён. Нужен исходный файл ключа.")
        if path.stat().st_nlink != 1:
            raise StorageError("Исходная база имеет дополнительные жёсткие ссылки.")
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".sverka-") as work:
        staged = Path(work) / "new.sqlite3"
        key = secrets.token_bytes(32)
        with key_path(staged).open("xb") as f:
            _private(key_path(staged))
            f.write(protect(key))
            f.flush()
            os.fsync(f.fileno())
        if _read_key(staged) != key:
            raise StorageError("Система не смогла восстановить ключ.")
        staged.touch(exist_ok=False)
        _private(staged)
        if existed:
            _convert(path, staged, key)
        else:
            with closing(_open(staged, key, 5)) as db:
                db.execute("PRAGMA user_version=0")
            with closing(connect(staged)) as db:
                _check(db)
        for base in (staged, path):
            if any(Path(str(base)+suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
                raise StorageError("Остались служебные файлы базы. Закройте другие экземпляры приложения.")
        # При отказе исходная БД остаётся. Файл ключа никогда не заменяем.
        _publish(key_path(staged), key_path(path))
        try:
            if existed:
                os.replace(staged, path)
            else:
                _publish(staged, path)
        except OSError:
            _publish(key_path(path), key_path(staged))
            raise


def initialize(path: Path):
    if os.name != "nt" and sys.platform not in ("darwin", "linux"):
        raise StorageError("Эта операционная система не поддерживается.")
    path = Path(path).absolute()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or key_path(path).is_symlink():
        raise StorageError("Для защиты хранилища используйте обычные файлы.")
    if os.name == "nt" and os.path.lexists(str(path) + ".keyring"):
        raise StorageError("Для переноса базы из macOS или Linux восстановите переносимую резервную копию.")
    if os.name == "posix" and os.path.lexists(str(path) + ".dpapi"):
        raise StorageError("Для переноса базы из Windows восстановите переносимую резервную копию.")
    try:
        with _initializing(path):
            if os.name == "posix":
                for entry in path, key_path(path):
                    if os.path.lexists(entry):
                        info = entry.lstat()
                        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                            raise StorageError("Для защиты хранилища используйте личные обычные файлы без ссылок.")
            _install(path)
    except KeyProtectionError as error:
        raise StorageError(str(error)) from None
    except (OSError, sql.Error):
        raise StorageError("Хранилище недоступно. Проверьте профиль пользователя, место и права на папку.") from None
