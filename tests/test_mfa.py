"""Подключение второго фактора, одноразовые коды и сеансы на временной базе."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from secrets import token_urlsafe
from threading import Barrier

import pyotp
import pytest
from werkzeug.security import check_password_hash

from review import accounts, mfa, server


LOGIN = {"email": "employee@example.test", "password": token_urlsafe(16)}
PASSWORD = {"current_password": LOGIN["password"]}
MFA = "/api/auth/mfa/"
SECURITY = "/api/auth/security"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    monkeypatch.setattr(accounts, "time", lambda: 1_800_000_000)
    app = server.create_app(tmp_path / "test.sqlite3")
    app.config["TESTING"] = True
    return app


@pytest.fixture
def owner(app):
    client = app.test_client()
    assert client.post("/api/auth/register", json=dict(LOGIN, name="Сотрудник")).status_code == 201
    return client


def advance(monkeypatch, seconds):
    later = accounts.time() + seconds
    monkeypatch.setattr(accounts, "time", lambda: later)


def start(client):
    response = client.post(MFA + "start", json=PASSWORD)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.json["expires_in"] == mfa.LIFETIME
    prefix, data = response.json["qr"].split(",", 1)
    assert prefix == "data:image/png;base64" and b64decode(data).startswith(b"\x89PNG\r\n\x1a\n")
    return pyotp.TOTP(response.json["secret"])


def enable(client, totp):
    response = client.post(MFA + "enable", json={"code": totp.at(accounts.time())})
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    codes = response.json["codes"]
    assert len(set(codes)) == len(codes) == 8
    return codes


def login(client, code):
    return client.post("/api/auth/login", json=dict(LOGIN, code=code))


def test_setup_requires_password_and_is_bound_to_session(app, owner):
    other = app.test_client()
    assert other.post(MFA + "start", json=PASSWORD).status_code == 401
    assert other.post("/api/auth/login", json=LOGIN).status_code == 200
    assert owner.post(MFA + "start", json={"current_password": "ошибка"}).status_code == 400
    totp = start(owner)
    assert owner.get(SECURITY).json["enabled"] is False
    code = {"code": totp.at(accounts.time())}
    assert other.post(MFA + "enable", json=code).status_code == 409
    assert owner.post(MFA + "enable", json={"code": "123"}).status_code == 400
    previous = owner.get_cookie(accounts.COOKIE, path="/api").value
    codes = enable(owner, totp)
    assert other.get(SECURITY).status_code == 401
    assert owner.get_cookie(accounts.COOKIE, path="/api").value != previous
    other.set_cookie(accounts.COOKIE, previous, path="/api")
    assert other.get(SECURITY).status_code == 401
    assert owner.post(MFA + "start", json=PASSWORD).status_code == 409
    status = owner.get(SECURITY)
    assert status.json["enabled"] is True and status.json["remaining"] == len(codes)
    visible = status.text + owner.get("/api/events").text + owner.get("/api/auth/session").text
    assert all(value not in visible for value in [totp.secret, *codes])
    with app.extensions["reports"].connect() as db:
        hashes, = db.execute("SELECT recovery_hashes FROM users").fetchone()
        assert set(json.loads(hashes)) == {
            sha256(code.replace("-", "").encode("ascii")).hexdigest() for code in codes
        }


@pytest.mark.parametrize("cancel", [True, False], ids=["cancelled", "expired"])
def test_cancelled_or_expired_setup_needs_a_fresh_secret(owner, monkeypatch, cancel):
    totp = start(owner)
    if cancel:
        assert owner.post(MFA + "cancel", json={}).status_code == 200
    else:
        advance(monkeypatch, mfa.LIFETIME)
    # Код рассчитан на момент подтверждения, даже когда сама настройка уже истекла.
    assert owner.post(MFA + "enable", json={"code": totp.at(accounts.time())}).status_code == 409
    assert owner.get(SECURITY).json["enabled"] is False
    fresh = start(owner)
    assert fresh.secret != totp.secret
    enable(owner, fresh)


def test_password_alone_does_not_login_and_totp_cannot_be_reused(app, owner, monkeypatch):
    totp = start(owner)
    enable(owner, totp)
    guest = app.test_client()
    response = guest.post("/api/auth/login", json=LOGIN)
    assert response.status_code == 202 and response.json == {"mfa_required": True}
    assert "Set-Cookie" not in response.headers and guest.get(SECURITY).status_code == 401
    assert login(guest, totp.at(accounts.time())).status_code == 400
    advance(monkeypatch, 4 * totp.interval)
    value = totp.at(accounts.time())
    assert login(guest, value).status_code == 200
    assert guest.get(SECURITY).json["remaining"] == 8
    assert login(app.test_client(), value).status_code == 400
    assert owner.post(MFA + "disable", json=dict(PASSWORD, code=value)).status_code == 400


def test_recovery_code_is_consumed_once_and_only_after_password_verification(app, owner):
    codes = enable(owner, start(owner))
    guest = app.test_client()
    wrong = dict(LOGIN, password="ошибка", code=codes[0])
    assert guest.post("/api/auth/login", json=wrong).status_code == 401
    assert owner.get(SECURITY).json["remaining"] == len(codes)
    assert login(guest, codes[0].lower().replace("-", " ")).status_code == 200
    assert login(app.test_client(), codes[0]).status_code == 400
    assert owner.get(SECURITY).json["remaining"] == len(codes) - 1
    assert codes[0] not in owner.get("/api/events").text


def test_reissue_invalidates_old_codes_and_disable_clears_mfa(app, owner):
    codes = enable(owner, start(owner))
    other = app.test_client()
    assert login(other, codes[0]).status_code == 200
    assert owner.post(MFA + "reissue", json=dict(PASSWORD, code=codes[0])).status_code == 400
    response = owner.post(MFA + "reissue", json=dict(PASSWORD, code=codes[1]))
    assert response.status_code == 200
    fresh = response.json["codes"]
    assert len(set(fresh)) == len(codes) and set(fresh).isdisjoint(codes)
    assert other.get(SECURITY).status_code == 401
    assert login(other, codes[2]).status_code == 400
    assert login(other, fresh[0]).status_code == 200
    wrong = {"current_password": "ошибка", "code": fresh[1]}
    assert owner.post(MFA + "disable", json=wrong).status_code == 400
    assert other.get(SECURITY).json["enabled"] is True
    assert owner.post(MFA + "disable", json=dict(PASSWORD, code=fresh[1])).status_code == 200
    assert other.get(SECURITY).status_code == 401
    status = owner.get(SECURITY).json
    assert status["enabled"] is False and status["remaining"] == 0
    with app.extensions["reports"].connect() as db:
        row = db.execute("SELECT totp_secret, totp_counter, recovery_hashes FROM users").fetchone()
        assert tuple(row) == (None, None, None)
    assert other.post("/api/auth/login", json=LOGIN).status_code == 200


def test_failed_codes_share_attempt_limit_across_sessions_and_actions(app, owner, monkeypatch):
    codes = enable(owner, start(owner))
    for _ in range(accounts.ATTEMPTS):
        assert login(app.test_client(), "ошибка").status_code == 400
    assert login(app.test_client(), codes[0]).status_code == 429
    assert owner.post(MFA + "disable", json=dict(PASSWORD, code=codes[0])).status_code == 429
    advance(monkeypatch, accounts.WINDOW)
    assert login(app.test_client(), codes[0]).status_code == 200


@pytest.mark.parametrize("recovery", [False, True], ids=["totp", "recovery"])
def test_simultaneous_logins_accept_a_code_only_once(app, owner, monkeypatch, recovery):
    totp = start(owner)
    codes = enable(owner, totp)
    advance(monkeypatch, 4 * totp.interval)
    code = codes[0] if recovery else totp.at(accounts.time())
    ready = Barrier(2)

    def synchronize(stored, password):
        valid = check_password_hash(stored, password)
        ready.wait(timeout=10)
        return valid

    monkeypatch.setattr(accounts, "check_password_hash", synchronize)
    guests = [app.test_client(), app.test_client()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda client: login(client, code).status_code, guests))
    assert sorted(results) == [200, 400]
    assert sorted(client.get(SECURITY).status_code for client in guests) == [200, 401]
    assert owner.get(SECURITY).json["remaining"] == (7 if recovery else 8)


def test_session_list_and_revocation_are_scoped_to_owner(app, owner):
    second, third, colleague = (app.test_client() for _ in range(3))
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/111 Edg/111"}
    assert second.post("/api/auth/login", json=LOGIN, headers=headers).status_code == 200
    assert third.post("/api/auth/login", json=LOGIN).status_code == 200
    data = {"name": "Коллега", "email": "other@example.test", "password": token_urlsafe(16)}
    assert colleague.post("/api/auth/register", json=data).status_code == 201
    sessions = owner.get(SECURITY).json["sessions"]
    assert [s["current"] for s in sessions] == [True, False, False]
    target = second.get(SECURITY).json["sessions"][0]["id"]
    assert dict(id=target, browser="Microsoft Edge", platform="Windows", current=False,
                started_at=accounts.time(), expires_at=accounts.time() + accounts.SESSION_SECONDS) in sessions
    foreign = colleague.get(SECURITY).json["sessions"][0]["id"]
    assert foreign not in {s["id"] for s in sessions}

    def revoke(public_id, password=PASSWORD):
        return owner.post(f"/api/auth/sessions/{public_id}/revoke", json=password).status_code

    assert revoke(sessions[0]["id"]) == revoke(foreign) == 404
    assert revoke(target, {"current_password": "ошибка"}) == 400
    assert second.get(SECURITY).status_code == 200
    assert revoke(target) == 200
    assert revoke(target) == 404
    assert second.get(SECURITY).status_code == 401
    assert len(owner.get(SECURITY).json["sessions"]) == 2
    assert third.get(SECURITY).status_code == colleague.get(SECURITY).status_code == 200


def test_expired_session_is_hidden_and_cannot_be_revoked(app, owner, monkeypatch):
    old = owner.get(SECURITY).json["sessions"][0]
    advance(monkeypatch, 60)
    newer = app.test_client()
    assert newer.post("/api/auth/login", json=LOGIN).status_code == 200
    assert len(newer.get(SECURITY).json["sessions"]) == 2
    advance(monkeypatch, old["expires_at"] - accounts.time())
    assert owner.get(SECURITY).status_code == 401
    sessions = newer.get(SECURITY).json["sessions"]
    assert len(sessions) == 1 and sessions[0]["current"] is True
    assert newer.post(f"/api/auth/sessions/{old['id']}/revoke", json=PASSWORD).status_code == 404
