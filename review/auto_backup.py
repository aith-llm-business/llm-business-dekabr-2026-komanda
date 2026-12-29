"""Автоматические снимки зашифрованной базы в текущем профиле пользователя."""

from datetime import datetime, timezone
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import time
from uuid import uuid4

import sqlcipher3 as sql
from flask import abort, jsonify, request

from . import accounts, backup, database
from .validation import _object

INTERVAL = 24 * 60 * 60
MAX_COPIES = 7
MAX_AGE = 7 * INTERVAL
POLL_SECONDS = 60
SNAPSHOT = re.compile(r"snapshot-(\d{10})-([a-f0-9]{32})")
FILE_NAME = "reviews.sqlite3"
KEY_NAME = database.key_path(Path(FILE_NAME)).name


def _regular(path: Path, *, directory=False):
    """Распознаём только обычные файлы или каталоги, включая проверку на junction."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    return kind(info.st_mode) and (directory or info.st_nlink == 1)


def _entry_exists(path: Path):
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


class AutomaticBackups:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.root = self.path.with_name(self.path.name + ".backups")
        self.flag = self.root / "enabled"
        self._wake = Event()
        self._stop = Event()
        self._thread = None
        self._failed = False

    def _folder(self, create=False):
        if create:
            try:
                self.root.mkdir(mode=0o700)
            except FileExistsError:
                pass
            else:
                try:
                    database._private(self.root)
                except Exception:
                    self.root.rmdir()
                    raise
        if _regular(self.root, directory=True):
            return True
        if _entry_exists(self.root):
            raise backup.BackupError("Папка автоматических копий недоступна.")
        return False

    def _enabled(self):
        if _regular(self.flag):
            if self.flag.stat().st_size != 0:
                raise backup.BackupError("Настройка автоматических копий повреждена.")
            return True
        if _entry_exists(self.flag):
            raise backup.BackupError("Настройка автоматических копий недоступна.")
        return False

    def configure(self, enabled: bool):
        with database._initializing(self.root / "configuration"):
            if not self._folder(create=enabled):
                return
            current = self._enabled()
            if enabled and not current:
                with self.flag.open("xb"):
                    pass
                try:
                    database._private(self.flag)
                except Exception:
                    self.flag.unlink(missing_ok=True)
                    raise
            if current and not enabled:
                self.flag.unlink()
        self._wake.set()

    def _snapshots(self):
        copies = []
        for folder in self.root.iterdir():
            match = SNAPSHOT.fullmatch(folder.name)
            if (match and _regular(folder, directory=True)
                    and {entry.name for entry in folder.iterdir()} == {FILE_NAME, KEY_NAME}
                    and _regular(folder / FILE_NAME) and _regular(folder / KEY_NAME)):
                copies.append((int(match[1]), folder))
        return sorted(copies, reverse=True)

    def _move_folder(self, source, destination):
        if (source.resolve().parent != self.root or destination.resolve().parent != self.root
                or not _regular(source, directory=True) or _entry_exists(destination)):
            raise backup.BackupError("Папка снимка недоступна.")
        source.rename(destination)

    def status(self):
        enabled, copies = False, []
        try:
            if self._folder():
                enabled = self._enabled()
                copies = self._snapshots()
            state = "failed" if self._failed else (
                "disabled" if not enabled else "ready" if copies else "pending"
            )
        except (OSError, backup.BackupError):
            state = "failed"
        last = datetime.fromtimestamp(copies[0][0], tz=timezone.utc) if copies else None
        return dict(enabled=enabled, state=state, copies=len(copies),
                    last_success=last.isoformat() if last else None)

    def _prune(self, now):
        for index, (timestamp, folder) in enumerate(self._snapshots()):
            if index < MAX_COPIES and now - timestamp < MAX_AGE:
                continue
            # Меняем имя целого снимка перед удалением. Незнакомые каталоги и ссылки пропускаем.
            self._move_folder(folder, self.root / folder.name.replace("snapshot-", "retired-", 1))
        for folder in self.root.iterdir():
            if not folder.name.startswith("retired-") or not _regular(folder, directory=True):
                continue
            if not SNAPSHOT.fullmatch(folder.name.replace("retired-", "snapshot-", 1)):
                continue
            children = list(folder.iterdir())
            if any(child.name not in (FILE_NAME, KEY_NAME) or not _regular(child) for child in children):
                continue
            for child in children:
                child.unlink()
            folder.rmdir()

    def _take_snapshot(self):
        # Подготовка и проверка идут в отдельной папке. Оба файла публикуются одним rename.
        with TemporaryDirectory(dir=self.root, prefix=".pending-") as temporary:
            staged = Path(temporary)
            if staged.resolve().parent != self.root or not _regular(staged, directory=True):
                raise backup.BackupError("Папка снимка недоступна.")
            database._private(staged)
            backup.copy_local(self.path, staged / FILE_NAME)
            with database._initializing(self.root / "configuration"):
                if not self._stop.is_set() and self._enabled():
                    stamp = int(time())
                    self._move_folder(staged, self.root / f"snapshot-{stamp:010d}-{uuid4().hex}")

    def run_due(self):
        """Снимок не чаще раза в сутки независимо от перезапусков."""
        if not self._folder():
            return
        with database._initializing(self.root / "schedule"):
            now = int(time())
            self._prune(now)
            copies = self._snapshots()
            if (self._enabled() and not self._stop.is_set()
                    and (not copies or now - copies[0][0] >= INTERVAL)):
                self._take_snapshot()
                self._prune(int(time()))

    def _work(self):
        while not self._stop.is_set():
            self._wake.clear()
            try:
                self.run_due()
                self._failed = False
            except Exception:
                # Статус виден администратору. Детали исключений могут включать пути файлов.
                self._failed = True
            self._wake.wait(POLL_SECONDS)

    def start(self):
        if self._thread is None:
            self._thread = Thread(target=self._work, name="sverka-backups", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=4)


def install(app, db_path):
    service = AutomaticBackups(db_path)
    app.extensions["automatic_backups"] = service

    @app.get("/api/admin/automatic-backups")
    def automatic_backups_status():
        store = app.extensions["reports"]
        with store.connect() as db:
            accounts._admin(db)
        return jsonify(service.status())

    @app.post("/api/admin/automatic-backups")
    def update_automatic_backups():
        if os.name == "nt":
            from pywintypes import error as WindowsError
        else:
            WindowsError = OSError

        store = app.extensions["reports"]
        with store.connect() as db:
            user = accounts._admin(db)
        data = _object(request.get_json(), {"enabled", "current_password"})
        password = data["current_password"]
        if (type(data["enabled"]) is not bool or not isinstance(password, str)
                or re.search(r"[\ud800-\udfff]", password)):
            abort(400, "Укажите, нужны ли автоматические копии, и подтвердите пароль.")
        verified = app.extensions["verify_account_password"](user["email"], password, current=True)
        try:
            with store.connect(write=True) as db:
                current = accounts._admin(db)
                valid = db.execute("SELECT 1 FROM users WHERE id = ? AND password_hash = ?",
                                   (current["id"], verified["password_hash"])).fetchone()
                if not valid or current["id"] != verified["id"]:
                    abort(401, "Учётная запись изменилась. Войдите заново.")
                service.configure(data["enabled"])
                db.execute("DELETE FROM login_attempts WHERE email_digest=?", (accounts._digest(user["email"]),))
        except (OSError, backup.BackupError, database.StorageError, WindowsError):
            abort(503, "Не удалось изменить настройку. Проверьте права на папку резервных копий.")
        return jsonify(service.status())

    return service
