"""Локальные учётные записи, сеансы и журнал действий в базе проверок."""

import json
import re
import secrets
import sqlcipher3 as sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import uuid4

from flask import Flask, abort, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from . import mfa
from .database import connect as connect_store
from .validation import _object

COOKIE = "sverka_session"
SESSION_SECONDS = 12 * 60 * 60
ATTEMPTS = 5
WINDOW = 60
INVALID_LOGIN = "Неверная почта или пароль."
PUBLIC = {"/api/status", "/api/auth/session", "/api/auth/register", "/api/auth/login"}
ROLES = {"admin": "Администратор", "employee": "Сотрудник", "approver": "Согласующий"}
EMAIL = re.compile(
    r"[a-z0-9!#$%&'*+/=?^_{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_{|}~-]+)*@"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
)


def record(db: sqlite3.Connection, user_id: str, action: str, report_id: str | None = None) -> None:
    """Записать действие в транзакции вызывающего кода. Имя сохраняется на момент события."""
    db.execute("""
        INSERT INTO events (at, user_id, actor, action, report_id)
        VALUES (?, ?, (SELECT name FROM users WHERE id = ?), ?, ?)
    """, (datetime.now(timezone.utc).isoformat(), user_id, user_id, action, report_id))


def _digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def _cookie_name() -> str:
    return current_app.config.get("SVERKA_SESSION_COOKIE", COOKIE)


def _cookie_digest() -> str | None:
    token = request.cookies.get(_cookie_name(), "")
    return _digest(token) if re.fullmatch(r"[a-zA-Z0-9_-]{43}", token) else None


def _active_user(db: sqlite3.Connection) -> dict | None:
    row = db.execute("""
        SELECT u.id, u.name, u.email, u.role FROM users u
        JOIN sessions s ON s.user_id = u.id WHERE s.digest = ? AND s.expires_at > ? AND u.suspended = 0
    """, (_cookie_digest(), int(time()))).fetchone()
    return dict(zip(("id", "name", "email", "role"), row)) if row else None


def require_user(db: sqlite3.Connection) -> dict:
    """Повторно проверить сеанс и получить текущую роль в транзакции операции."""
    user = _active_user(db)
    if not user:
        abort(401, "Войдите в учётную запись.")
    return user


def _admin(db: sqlite3.Connection) -> dict:
    user = require_user(db)
    if user["role"] != "admin":
        abort(403, "Управлять пользователями может только администратор.")
    return user


def _fields(*keys: str) -> dict:
    data = _object(request.get_json(), set(keys))
    for value in data.values():
        if not isinstance(value, str) or re.search(r"[\ud800-\udfff]", value):
            abort(400, "Заполните поля текстом.")
    return data


def _name(value: str) -> str:
    value = value.strip()
    if not 2 <= len(value) <= 80 or not value.isprintable():
        abort(400, "Укажите имя длиной от 2 до 80 символов.")
    return value


def _email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 254 or len(value.partition("@")[0]) > 64 or not EMAIL.fullmatch(value):
        abort(400, "Укажите корректный адрес электронной почты.")
    return value


def _validate_password(password: str) -> None:
    if not 8 <= len(password) <= 128 or not password.strip():
        abort(400, "Пароль должен содержать от 8 до 128 символов.")


def _user(db, user_id):
    row = db.execute("SELECT id, name, email, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        abort(404, "Пользователь не найден.")
    return dict(row)


def _own_profile(db: sqlite3.Connection, user: dict) -> dict:
    """Личные настройки доступны только владельцу и не входят в справочник сотрудников."""
    enabled, = db.execute("SELECT season_enabled FROM users WHERE id = ?", (user["id"],)).fetchone()
    return dict(user, season_enabled=bool(enabled))


def _start_session(db, user_id, action, **extra):
    user = _user(db, user_id)
    token = secrets.token_urlsafe(32)
    now = int(time())
    db.execute("DELETE FROM sessions WHERE digest = ? OR expires_at <= ?", (_cookie_digest(), now))
    agent = request.headers.get("User-Agent", "")
    db.execute("""INSERT INTO sessions (digest, user_id, expires_at, public_id, browser, platform, started_at)
                  VALUES (?, ?, ?, ?, ?, ?, ?)""",
               (_digest(token), user_id, now + SESSION_SECONDS, str(uuid4()),
                mfa.browser_name(agent), mfa.platform_name(agent), now))
    db.execute("DELETE FROM login_attempts WHERE email_digest = ?", (_digest(user["email"]),))
    record(db, user_id, action)
    response = jsonify(user=_own_profile(db, user), **extra)
    response.set_cookie(_cookie_name(), token, max_age=SESSION_SECONDS, path="/api", secure=request.is_secure,
                        httponly=True, samesite="Strict")
    return response


def install(app: Flask, db_path: Path) -> None:
    with closing(connect_store(db_path)) as db, db:
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL CHECK(role IN ('admin', 'employee', 'approver')),
                password_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS login_attempts (
                email_digest TEXT NOT NULL, at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, at TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id),
                actor TEXT NOT NULL, action TEXT NOT NULL, report_id TEXT
            );
            CREATE INDEX IF NOT EXISTS personal_events ON events(user_id, id DESC);
        """)
        if "season_enabled" not in {row[1] for row in db.execute("PRAGMA table_info(users)")}:
            db.execute("""
                ALTER TABLE users ADD COLUMN season_enabled INTEGER NOT NULL
                DEFAULT 1 CHECK(season_enabled IN (0, 1))
            """)

        if "suspended" not in {row[1] for row in db.execute("PRAGMA table_info(users)")}:
            db.execute("""
                ALTER TABLE users ADD COLUMN suspended INTEGER NOT NULL
                DEFAULT 0 CHECK(suspended IN (0, 1))
            """)
        if app.config.get("ALLOW_COURSE"):
            # Ключ моделей действует только в рамках текущего запуска. Старая
            # вкладка не должна получить доступ к заново выданному бюджету.
            db.execute("DELETE FROM sessions")
        else:
            db.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time()),))
        mfa.migrate(db, int(time()))
        db.execute("DELETE FROM login_attempts WHERE at <= ?", (int(time()) - WINDOW,))

    @contextmanager
    def database(write=False):
        with closing(connect_store(db_path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @app.before_request
    def authenticate():
        if request.path.startswith("/api/") and request.path not in PUBLIC:
            with database() as db:
                g.user = require_user(db)

    @app.get("/api/auth/session")
    def session_info():
        with database() as db:
            first = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
            user = _active_user(db)
            if app.config["CLOSED_REGISTRATION"]:
                return jsonify(user=_own_profile(db, user) if user else None, first=False, registration_closed=True)
            return jsonify(user=_own_profile(db, user) if user else None, first=first)

    @app.post("/api/auth/register")
    def register():
        if app.config["CLOSED_REGISTRATION"]:
            abort(403, "Регистрация закрыта. Обратитесь к администратору.")
        data = _fields("name", "email", "password")
        name, email = _name(data["name"]), _email(data["email"])
        _validate_password(data["password"])
        password_hash = generate_password_hash(data["password"], method="scrypt")
        user_id = str(uuid4())
        with database(write=True) as db:
            if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                abort(409, "Этот адрес уже зарегистрирован. Войдите в учётную запись.")
            first = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
            db.execute("""
                INSERT INTO users (id, name, email, role, password_hash) VALUES (?, ?, ?, ?, ?)
            """, (user_id, name, email, "admin" if first else "employee", password_hash))
            if first:
                db.execute("UPDATE reports SET owner_id = ? WHERE owner_id IS NULL", (user_id,))
            return _start_session(db, user_id, "Регистрация учётной записи"), 201

    def reserve_attempt(email):
        # Учитываем и параллельные попытки, но не держим блокировку записи во время scrypt.
        with database(write=True) as db:
            now, key = int(time()), _digest(email)
            db.execute("DELETE FROM login_attempts WHERE at <= ?", (now - WINDOW,))
            total, personal = db.execute("""
                SELECT count(*), count(CASE WHEN email_digest = ? THEN 1 END) FROM login_attempts
            """, (key,)).fetchone()
            if personal >= ATTEMPTS or total >= 50:
                abort(429, "Слишком много попыток. Повторите через минуту.")
            db.execute("INSERT INTO login_attempts VALUES (?, ?)", (key, now))
            return db.execute("SELECT id, password_hash FROM users WHERE email = ? AND suspended = 0", (email,)).fetchone()

    def verify(email, password, *, current=False):
        if len(password) > 128:
            abort(400, "Допустимая длина пароля — до 128 символов.")
        row = reserve_attempt(email)
        if not row:
            # Не выдаём неизвестный адрес заметно более быстрым ответом.
            generate_password_hash(password, method="scrypt")
        if not row or not check_password_hash(row["password_hash"], password):
            if current:
                abort(400, "Неверный текущий пароль.")
            abort(401, INVALID_LOGIN)
        return row

    app.extensions["verify_account_password"] = verify

    @app.post("/api/auth/login")
    def login():
        payload = request.get_json()
        data = _fields("email", "password", "code") if isinstance(payload, dict) and "code" in payload else _fields("email", "password")
        row = verify(_email(data["email"]), data["password"])
        with database(write=True) as db:
            # За время вычисления scrypt пароль мог измениться в другой вкладке.
            account = db.execute("""SELECT id, totp_secret, totp_counter, recovery_hashes FROM users
                                    WHERE id = ? AND password_hash = ? AND suspended = 0""",
                                 (row["id"], row["password_hash"])).fetchone()
            if not account:
                abort(401, INVALID_LOGIN)
            if account["totp_secret"]:
                if "code" not in data:
                    return jsonify(mfa_required=True), 202
                action = mfa.consume(db, account, data["code"], int(time()))
                return _start_session(db, row["id"], action)
            return _start_session(db, row["id"], "Вход в систему")

    def current_account(db, verified):
        user = require_user(db)
        if not verified:
            abort(401, "Войдите в учётную запись.")
        row = db.execute("""SELECT id, totp_secret, totp_counter, recovery_hashes
                            FROM users WHERE id=? AND password_hash=? AND suspended=0""",
                         (user["id"], verified["password_hash"])).fetchone()
        if not row or verified["id"] != user["id"]:
            abort(401, "Учётная запись изменилась. Войдите заново.")
        return row

    @app.get("/api/auth/security")
    def security():
        with database() as db:
            user = require_user(db)
            enabled, hashes = db.execute(
                "SELECT totp_secret IS NOT NULL, recovery_hashes FROM users WHERE id=?", (user["id"],)
            ).fetchone()
            rows = db.execute("""
                SELECT public_id, browser, platform, started_at, expires_at, digest = ? AS current
                FROM sessions WHERE user_id=? AND expires_at>? ORDER BY current DESC, started_at DESC
            """, (_cookie_digest(), user["id"], int(time())))
            sessions = [dict(id=row["public_id"], browser=row["browser"] or "Браузер не определён",
                             platform=row["platform"], started_at=row["started_at"],
                             expires_at=row["expires_at"], current=bool(row["current"])) for row in rows]
            return jsonify(enabled=bool(enabled), remaining=len(json.loads(hashes or "[]")), sessions=sessions)

    @app.post("/api/auth/sessions/<uuid:session_id>/revoke")
    def revoke_session(session_id):
        verified = verify(g.user["email"], _fields("current_password")["current_password"], current=True)
        with database(write=True) as db:
            user = current_account(db, verified)
            if not db.execute("""DELETE FROM sessions WHERE user_id=? AND public_id=?
                                 AND digest<>? AND expires_at>?""",
                              (user["id"], str(session_id), _cookie_digest(), int(time()))).rowcount:
                abort(404, "Сеанс уже завершён или недоступен.")
            db.execute("DELETE FROM login_attempts WHERE email_digest=?", (_digest(g.user["email"]),))
            record(db, user["id"], "Завершён сеанс в другом браузере")
            return jsonify(ok=True)

    @app.post("/api/auth/mfa/start")
    def mfa_start():
        verified = verify(g.user["email"], _fields("current_password")["current_password"], current=True)
        with database(write=True) as db:
            user = current_account(db, verified)
            if user["totp_secret"]:
                abort(409, "Двухфакторный вход уже включён.")
            setup = mfa.enroll(user["id"])
            db.execute("UPDATE sessions SET setup_secret=?, setup_until=? WHERE digest=?",
                       (setup["secret"], int(time()) + mfa.LIFETIME, _cookie_digest()))
            return jsonify(**setup, expires_in=mfa.LIFETIME)

    @app.post("/api/auth/mfa/cancel")
    def mfa_cancel():
        _fields()
        with database(write=True) as db:
            require_user(db)
            db.execute("UPDATE sessions SET setup_secret=NULL, setup_until=NULL WHERE digest=?", (_cookie_digest(),))
            return jsonify(ok=True)

    @app.post("/api/auth/mfa/enable")
    def mfa_enable():
        code = _fields("code")["code"].strip()
        verified = reserve_attempt(g.user["email"])
        with database(write=True) as db:
            user = current_account(db, verified)
            now = int(time())
            setup = db.execute("SELECT setup_secret FROM sessions WHERE digest=? AND setup_until>?",
                               (_cookie_digest(), now)).fetchone()
            if user["totp_secret"] or not setup or not setup[0]:
                abort(409, "Начните настройку двухфакторного входа заново.")
            matched = mfa.counter(setup[0], code, now)
            if matched is None:
                abort(400, "Код не подходит. Проверьте часы устройства и введите новый код.")
            db.execute("UPDATE users SET totp_secret=?,totp_counter=? WHERE id=?",
                       (setup[0], matched, user["id"]))
            codes = mfa.issue_codes(db, user["id"])
            db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
            return _start_session(db, user["id"], "Включён двухфакторный вход", codes=codes)

    @app.post("/api/auth/mfa/disable")
    @app.post("/api/auth/mfa/reissue")
    def mfa_modify():
        data = _fields("current_password", "code")
        verified = verify(g.user["email"], data["current_password"], current=True)
        with database(write=True) as db:
            user = current_account(db, verified)
            mfa.consume(db, user, data["code"], int(time()))
            db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
            if request.path.endswith("/reissue"):
                codes = mfa.issue_codes(db, user["id"])
                return _start_session(db, user["id"], "Обновлены резервные коды", codes=codes)
            db.execute("""UPDATE users SET totp_secret=NULL, totp_counter=NULL, recovery_hashes=NULL
                          WHERE id=?""", (user["id"],))
            return _start_session(db, user["id"], "Отключён двухфакторный вход")

    @app.post("/api/auth/logout")
    def logout():
        with database(write=True) as db:
            user = require_user(db)
            db.execute("DELETE FROM sessions WHERE digest = ?", (_cookie_digest(),))
            record(db, user["id"], "Выход из системы")
        response = jsonify(ok=True)
        response.delete_cookie(_cookie_name(), path="/api", secure=request.is_secure, httponly=True, samesite="Strict")
        return response

    @app.post("/api/auth/logout-others")
    def logout_others():
        password = _fields("current_password")["current_password"]
        verify(g.user["email"], password, current=True)
        with database(write=True) as db:
            # Пока проверялся пароль, сеанс мог истечь или быть отозван.
            user = require_user(db)
            # Замена текущего токена также отзывает его возможные копии.
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
            return _start_session(db, user["id"], "Завершены другие сеансы")

    @app.patch("/api/auth/profile")
    def profile():
        name = _name(_fields("name")["name"])
        with database(write=True) as db:
            user = require_user(db)
            db.execute("UPDATE users SET name = ? WHERE id = ?", (name, user["id"]))
            record(db, user["id"], "Изменено имя в профиле")
            return jsonify(user=_own_profile(db, dict(user, name=name)))

    @app.patch("/api/account/season")
    def update_season():
        enabled = _object(request.get_json(), {"enabled"})["enabled"]
        if type(enabled) is not bool:
            abort(400, "Включите или выключите праздничное оформление.")
        with database(write=True) as db:
            user = require_user(db)
            db.execute("UPDATE users SET season_enabled = ? WHERE id = ?", (enabled, user["id"]))
            return jsonify(user=dict(user, season_enabled=enabled))

    @app.post("/api/auth/password")
    def change_password():
        data = _fields("current_password", "password")
        _validate_password(data["password"])
        verify(g.user["email"], data["current_password"], current=True)
        password_hash = generate_password_hash(data["password"], method="scrypt")
        with database(write=True) as db:
            user = require_user(db)
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user["id"]))
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
            return _start_session(db, user["id"], "Изменён пароль")

    @app.get("/api/users")
    def users():
        with database() as db:
            _admin(db)
            rows = db.execute("SELECT id, name, email, role, suspended FROM users ORDER BY name, email")
            return jsonify([dict(row, suspended=bool(row["suspended"])) for row in rows])

    @app.patch("/api/users/<user_id>/access")
    def access(user_id):
        data = _object(request.get_json(), {"current_password", "suspended"})
        suspended, password = data["suspended"], data["current_password"]
        if type(suspended) is not bool or not isinstance(password, str) or re.search(r"[\ud800-\udfff]", password):
            abort(400, "Проверьте параметры доступа.")
        if g.user["role"] != "admin" or user_id == g.user["id"]:
            abort(403, "Недостаточно прав для изменения доступа.")
        verify(g.user["email"], password, current=True)
        with database(write=True) as db:
            admin = _admin(db)
            target = _user(db, user_id)
            if db.execute("UPDATE users SET suspended=? WHERE id=? AND suspended<>?",
                          (suspended, user_id, suspended)).rowcount:
                db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
                action = "Доступ закрыт" if suspended else "Доступ восстановлен"
                record(db, admin["id"], f"{action} — {target['name']} · № {user_id[:8].upper()}")
            return jsonify(user=dict(target, suspended=suspended))

    @app.patch("/api/users/<user_id>")
    def change_role(user_id):
        role = _fields("role")["role"]
        with database(write=True) as db:
            admin = _admin(db)
            if role not in ROLES:
                abort(400, "Выберите роль из списка.")
            if user_id == admin["id"]:
                abort(403, "Нельзя менять собственную роль.")
            target = _user(db, user_id)
            if db.execute("SELECT suspended FROM users WHERE id=?", (user_id,)).fetchone()[0]:
                abort(409, "Доступ закрыт. Обновите список пользователей.")
            if target["role"] == role:
                return jsonify(user=target)
            if db.execute("SELECT 1 FROM reports WHERE assignee_id = ? LIMIT 1", (user_id,)).fetchone():
                abort(409, "Сначала попросите владельца отозвать доступ к назначенной проверке.")
            db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
            record(db, admin["id"], f"Пользователю {target['name']} назначена роль «{ROLES[role]}»")
            return jsonify(user=_user(db, user_id))

    @app.get("/api/approvers")
    def approvers():
        with database() as db:
            rows = db.execute("""
                SELECT id, name FROM users
                WHERE suspended = 0 AND role IN ('admin', 'approver') AND id <> ? ORDER BY name, id
            """, (g.user["id"],))
            return jsonify([dict(row) for row in rows])

    @app.get("/api/events")
    def events():
        with database() as db:
            user = require_user(db)
            query = "SELECT at, actor, action, report_id FROM events"
            args = ()
            if user["role"] != "admin":
                query += " WHERE user_id = ?"
                args = (user["id"],)
            rows = db.execute(query + " ORDER BY id DESC LIMIT 100", args)
            return jsonify([dict(row) for row in rows])
