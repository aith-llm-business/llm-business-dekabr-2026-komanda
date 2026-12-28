"""Перенос между профилями Windows с отдельным паролем. Только интерактивная консоль."""

import argparse
import getpass
import os
from pathlib import Path
import sys
import tempfile
import warnings
from contextlib import closing

import sqlcipher3 as sql

from . import database

PORTABLE_ID = int.from_bytes(b"SVB1", "big")
JOURNALS = ("-wal", "-shm", "-journal")


class BackupError(RuntimeError):
    """Только фиксированные сообщения без пароля и содержимого документов."""


def _validate_password(password):
    if (not 16 <= len(password) <= 256 or not password.strip() or "\0" in password
            or password.lower().startswith("x'")):
        raise BackupError("Используйте отдельную парольную фразу длиной от 16 до 256 символов.")


def _ask():
    if not sys.stdin.isatty():
        raise BackupError("Откройте интерактивную консоль Windows.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Пароль переносимой копии (ввод скрыт) ")
        _validate_password(password)
        if password != getpass.getpass("Повторите пароль "):
            raise BackupError("Пароли не совпадают.")
    return password


def _require_new(path):
    if any(os.path.lexists(str(path) + suffix) for suffix in ("", ".dpapi", *JOURNALS)):
        raise BackupError("Выберите новое имя. Файл назначения или его служебные файлы уже существуют.")


def _schema(db, alias):
    rows = db.execute(f"SELECT type, name, sql FROM {alias}.sqlite_master ORDER BY type, name").fetchall()
    tables = {name for kind, name, _ in rows if kind=="table"}
    if (not database.TABLES <= tables <= (database.TABLES | database.OPTIONAL_TABLES)
            or any(kind not in ("table", "index") or "VIRTUAL TABLE" in (code or "").upper()
                   for kind, _, code in rows)):
        raise BackupError("Эта версия базы не поддерживается.")
    return rows


def _copy(db, source, target):
    # Удерживаем единый снимок базы и сверяем данные до завершения транзакции.
    db.execute("BEGIN")
    if source == "portable" and db.execute("PRAGMA portable.application_id").fetchone() != (PORTABLE_ID,):
        raise BackupError("Выберите переносимую копию «Сверки».")
    schema = _schema(db, source)
    version = int(db.execute(f"PRAGMA {source}.user_version").fetchone()[0])
    db.execute("SELECT sqlcipher_export(?, ?)", (target, source)).fetchall()
    db.execute(f"PRAGMA {target}.user_version={version}")
    if target == "portable":
        db.execute(f"PRAGMA portable.application_id={PORTABLE_ID}")
    db.execute(f"DELETE FROM {target}.sessions")
    if schema != _schema(db, target):
        raise BackupError("Не удалось подтвердить совпадение схем.")
    for name in {name for kind,name,_ in schema if kind=="table"} - {"sessions"}:
        left = db.execute(f"SELECT * FROM {source}.{name} ORDER BY rowid")
        right = db.execute(f"SELECT * FROM {target}.{name} ORDER BY rowid")
        while True:
            row = left.fetchone()
            if row != right.fetchone():
                raise BackupError("Не удалось подтвердить совпадение записей.")
            if row is None:
                break
    db.commit()


def _verify(db):
    database._check(db)
    if db.execute("PRAGMA foreign_key_check").fetchone() or db.execute("SELECT 1 FROM sessions").fetchone():
        raise BackupError("Проверка содержимого резервной копии не пройдена.")


def copy_local(source: Path, output: Path, *, check_source=False):
    """Проверенный снимок в новом файле с собственным ключом Windows."""
    _require_new(output)
    if not source.is_file() or source.is_symlink() or database.key_path(source).is_symlink():
        raise BackupError("Проверьте исходную базу и её файл ключа.")
    if check_source and any(os.path.lexists(str(source) + suffix) for suffix in JOURNALS):
        raise BackupError("Выберите завершённую резервную копию без файлов журнала.")
    database.initialize(output)
    with closing(database.connect(source)) as db:
        if check_source:
            _verify(db)
        db.execute("ATTACH DATABASE ? AS local_snapshot KEY ?", (
            str(output), database._raw(database._read_key(output)),
        ))
        db.execute("PRAGMA local_snapshot.secure_delete=ON")
        db.execute("PRAGMA local_snapshot.synchronous=FULL")
        _copy(db, "main", "local_snapshot")
        db.execute("DETACH DATABASE local_snapshot")
    with closing(database.connect(output)) as verify:
        _verify(verify)
    if any(os.path.lexists(str(output) + suffix) for suffix in JOURNALS):
        raise BackupError("Запись резервной копии не завершена.")


def _export(source, output, password):
    output.touch(exist_ok=False)
    database._private(output)
    with closing(database.connect(source)) as db:
        db.execute("ATTACH DATABASE ? AS portable KEY ?", (str(output), password))
        _copy(db, "main", "portable")
        db.execute("DETACH DATABASE portable")
    with closing(sql.connect(output.as_uri() + "?mode=ro", uri=True)) as verify:
        verify.set_key(password)
        verify.execute("PRAGMA trusted_schema=OFF")
        verify.execute("PRAGMA temp_store=MEMORY")
        _verify(verify)


def _restore(source, output, password):
    if any(os.path.lexists(str(source) + suffix) for suffix in JOURNALS):
        raise BackupError("Выберите завершённую переносимую копию без файлов журнала.")
    database.initialize(output)
    with closing(database.connect(output)) as db:
        db.execute("ATTACH DATABASE ? AS portable KEY ?", (source.as_uri() + "?mode=ro", password))
        if db.execute("PRAGMA portable.cipher_integrity_check").fetchone():
            raise BackupError("Копия повреждена.")
        _copy(db, "portable", "main")
        db.execute("DETACH DATABASE portable")
    with closing(database.connect(output)) as verify:
        _verify(verify)


def transfer(action: str, source: Path, destination: Path, password: str = ""):
    """Никогда не записывать в существующие файлы. Подготовка на том же разделе NTFS."""
    if action != "restore-local":
        _validate_password(password)
    source, destination = source.absolute(), destination.absolute()
    if action not in ("export", "restore", "restore-local") or os.name != "nt":
        raise BackupError("Нужна команда export, restore или restore-local в Windows.")
    if not source.is_file() or source.is_symlink() or not destination.parent.is_dir():
        raise BackupError("Проверьте исходный файл и каталог назначения.")
    if any(path.is_reserved() or ":" in path.name or path.name.endswith((" ", "."))
           for path in (source, destination)):
        raise BackupError("Укажите обычные имена файлов.")
    _require_new(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".sverka-transfer-") as folder:
        output = Path(folder) / "copy.sqlite3"
        try:
            if action == "export":
                _export(source, output, password)
            elif action == "restore":
                _restore(source, output, password)
            else:
                copy_local(source, output, check_source=True)
        except (sql.Error, database.StorageError):
            raise BackupError("Проверьте пароль, исходный файл, профиль Windows и место на диске.") from None
        if any(os.path.lexists(str(output) + suffix) for suffix in JOURNALS):
            raise BackupError("Запись не завершена.")
        # В Windows rename отказывает при существующем назначении.
        with database._initializing(destination):
            _require_new(destination)
            if action != "export":
                database.key_path(output).rename(database.key_path(destination))
            try:
                output.rename(destination)
            except OSError:
                if action != "export":
                    database.key_path(destination).rename(database.key_path(output))
                raise


def main():
    parser = argparse.ArgumentParser(description="Резервные копии зашифрованной базы «Сверки»")
    parser.add_argument("action", choices=("export", "restore", "restore-local"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        _require_new(args.destination)
        password = "" if args.action == "restore-local" else _ask()
        transfer(args.action, args.source, args.destination, password)
    except BackupError as error:
        parser.exit(1, str(error) + "\n")
    except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
        parser.exit(1, "Скрытый ввод прерван или недоступен.\n")
    except Exception:
        parser.exit(1, "Перенос не завершён. Проверьте пути и права доступа к локальным файлам.\n")
    print("Копия проверена и сохранена." if args.action == "export"
          else "База восстановлена с новым ключом Windows. Войдите в аккаунт заново.")


if __name__ == "__main__":
    main()
