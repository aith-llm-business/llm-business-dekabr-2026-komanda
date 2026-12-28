"""Выбор независимых баз и сеансов рабочего, демонстрационного и учебного режимов."""

from contextlib import closing
from pathlib import Path
import stat

import sqlcipher3 as sql

from . import database
from .database import StorageError
from .storage import ReportStore

INSTANCE = Path(__file__).resolve().parents[1] / "instance"
WORK_DB = INSTANCE / "reviews.sqlite3"
DEMO_DB = INSTANCE / "demo" / "rehearsal.sqlite3"
COURSE_DB = INSTANCE / "course" / "experiments.sqlite3"
DEMO_COOKIE = "sverka_demo_session"
COURSE_COOKIE = "sverka_course_session"
# SC + версия формата. В отличие от application_id эта метка сохраняется
# при локальном и переносимом резервном копировании (review.backup).
COURSE_VERSION = 0x53430001
WRONG_MODE = "Эта база относится к другому режиму. Запустите приложение без --db."


def _check_path(path: Path, course: bool) -> None:
    absolute = path.resolve()
    if course:
        if absolute in (WORK_DB.resolve(), DEMO_DB.resolve()):
            raise StorageError(WRONG_MODE)
        # Нельзя направить эксперимент в существующую базу или её ключ через
        # жёсткую ссылку, junction или символическую ссылку в папке режима.
        for item in (path.parent, path, database.key_path(path)):
            try:
                info = item.lstat()
            except FileNotFoundError:
                continue
            if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or (item != path.parent and info.st_nlink != 1)):
                raise StorageError(WRONG_MODE)
    elif absolute.is_relative_to(COURSE_DB.parent.resolve()):
        raise StorageError(WRONG_MODE)


def open_store(db_path, *, course: bool) -> ReportStore:
    path = Path(db_path) if db_path else (COURSE_DB if course else WORK_DB)
    try:
        _check_path(path, course)
        # Тот же реентерабельный mutex Windows, что и у database.initialize.
        # До миграций проверяем назначение существующего зашифрованного файла.
        with database._initializing(path):
            exists = path.exists()
            if exists and (course or database.key_path(path).exists()):
                with closing(database.connect(path)) as db:
                    version, = db.execute("PRAGMA user_version").fetchone()
                    if (version == COURSE_VERSION) != course:
                        raise StorageError(WRONG_MODE)
            if course and not exists:
                database.initialize(path)
                with closing(database.connect(path)) as db, db:
                    db.execute(f"PRAGMA user_version={COURSE_VERSION}")
            return ReportStore(path)
    except (OSError, sql.Error):
        raise StorageError("Проверьте доступ к базе и выбранный режим.") from None
