"""Временные ключи для проверки работы DPAPI. Файлы приложения не открываются."""
import secrets
import sys
import traceback

import pytest

from review import windows_keys as keys


def test_reject_invalid_inputs():
    for value in (None, "", b"", b"a"*31, b"a"*33, "x"*32, bytearray(32)):
        with pytest.raises(keys.KeyProtectionError):
            keys.protect(value)
    for value in (None, "", b"", b"x"*16_385):
        with pytest.raises(keys.KeyProtectionError):
            keys.unprotect(value)


def test_no_plaintext_fallback_without_dpapi(monkeypatch):
    monkeypatch.setitem(sys.modules, "win32crypt", None)
    for operation in (keys.protect, keys.unprotect):
        with pytest.raises(keys.KeyProtectionError):
            operation(secrets.token_bytes(32))


@pytest.mark.skipif(sys.platform != "win32", reason="Требуется DPAPI")
def test_user_scope_roundtrip_and_validation(monkeypatch):
    import win32crypt
    from win32cryptcon import CRYPTPROTECT_UI_FORBIDDEN

    original = win32crypt.CryptProtectData
    flags = []

    def observe(*args):
        flags.append(args[-1])
        return original(*args)

    monkeypatch.setattr(win32crypt, "CryptProtectData", observe)
    key = secrets.token_bytes(32)
    blob = keys.protect(key)
    assert flags == [CRYPTPROTECT_UI_FORBIDDEN]
    assert key not in blob and keys.unprotect(blob) == key
    for invalid in (blob[:10],
                    original(key, "Other", None, None, None, CRYPTPROTECT_UI_FORBIDDEN),
                    original(key[:-1], keys._LABEL, None, None, None, CRYPTPROTECT_UI_FORBIDDEN)):
        with pytest.raises(keys.KeyProtectionError):
            keys.unprotect(invalid)


@pytest.mark.skipif(sys.platform != "win32", reason="Требуется pywin32")
def test_hide_native_error(monkeypatch):
    import win32crypt

    marker = secrets.token_hex(16)

    def fail(*args):
        raise RuntimeError(marker)

    monkeypatch.setattr(win32crypt, "CryptUnprotectData", fail)
    with pytest.raises(keys.KeyProtectionError) as error:
        keys.unprotect(secrets.token_bytes(64))
    assert marker not in "".join(traceback.format_exception(error.value))
