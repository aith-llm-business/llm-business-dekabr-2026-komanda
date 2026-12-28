"""Второй фактор и список сеансов. Все записи меняются в транзакции аккаунта."""
from base64 import b32encode, b64encode
from hashlib import sha256
from io import BytesIO
import json
import re
import secrets
from uuid import uuid4

import pyotp
import qrcode
from flask import abort

LIFETIME = 300


def migrate(db, now):
    for table, fields in (
        ("users", {"totp_secret":"TEXT", "totp_counter":"INTEGER", "recovery_hashes":"TEXT"}),
        ("sessions", {"public_id":"TEXT", "browser":"TEXT", "platform":"TEXT", "started_at":"INTEGER",
                      "setup_secret":"TEXT", "setup_until":"INTEGER"}),
    ):
        existing = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        for column, kind in fields.items():
            if column not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    for digest, in db.execute("SELECT digest FROM sessions WHERE public_id IS NULL").fetchall():
        db.execute("UPDATE sessions SET public_id = ? WHERE digest = ?", (str(uuid4()), digest))
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_session_public ON sessions(public_id)")
    db.execute("UPDATE sessions SET setup_secret=NULL, setup_until=NULL WHERE setup_until<=?", (now,))


def browser_name(agent):
    # Не сохраняем идентификаторы устройства или полную строку User-Agent.
    for fragment, label in (
        ("YaBrowser/", "Яндекс Браузер"), ("Edg", "Microsoft Edge"), ("OPR/", "Opera"),
        ("Firefox/", "Firefox"), ("FxiOS/", "Firefox"), ("Chrome/", "Google Chrome"),
        ("CriOS/", "Google Chrome"), ("Safari/", "Safari"),
    ):
        if fragment in agent:
            return label
    return "Браузер не определён"


def platform_name(agent):
    """Грубая метка для узнавания сеанса, без модели устройства и версии ОС."""
    for token, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                        ("Windows", "Windows"), ("Macintosh", "macOS"), ("CrOS", "ChromeOS"),
                        ("Linux", "Linux")):
        if token in agent:
            return name
    return None


def enroll(user_id):
    secret = pyotp.random_base32()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user_id[:8].upper(), issuer_name="Сверка")
    buf = BytesIO()
    qrcode.make(uri).save(buf, format="PNG")
    return dict(secret=secret, qr="data:image/png;base64," + b64encode(buf.getvalue()).decode("ascii"))


def counter(secret, code, now, last=None):
    if re.fullmatch(r"[0-9]{6}", code):
        try:
            matched = pyotp.TOTP(secret).verify_and_get_timecode(code, for_time=now, valid_window=1)
            if last is None or matched > last:
                return matched
        except pyotp.OTPVerificationError:
            pass
    return None


def issue_codes(db, user_id):
    codes = [b32encode(secrets.token_bytes(15)).decode("ascii") for _ in range(8)]
    digests = [sha256(code.encode("ascii")).hexdigest() for code in codes]
    db.execute("UPDATE users SET recovery_hashes = ? WHERE id = ?", (json.dumps(digests), user_id))
    return ["-".join(code[i:i+6] for i in range(0,24,6)) for code in codes]


def consume(db, row, code, now):
    """Вызывать только внутри BEGIN IMMEDIATE. Ошибка откатывает и расход кода."""
    if not row["totp_secret"]:
        abort(409, "Двухфакторный вход уже отключён.")
    value = code.strip()
    matched = counter(row["totp_secret"], value, now, row["totp_counter"])
    if matched is not None:
        db.execute("UPDATE users SET totp_counter=? WHERE id=?", (matched, row["id"]))
        return "Вход с кодом приложения"
    recovery = value.replace("-", "").replace(" ", "").upper()
    if re.fullmatch(r"[A-Z2-7]{24}", recovery):
        digest = sha256(recovery.encode("ascii")).hexdigest()
        hashes = json.loads(row["recovery_hashes"] or "[]")
        remaining = [h for h in hashes if not secrets.compare_digest(h, digest)]
        if len(remaining) < len(hashes):
            db.execute("UPDATE users SET recovery_hashes=? WHERE id=?", (json.dumps(remaining), row["id"]))
            return "Вход с резервным кодом"
    abort(400, "Код не подходит или уже использован. Введите новый код.")
