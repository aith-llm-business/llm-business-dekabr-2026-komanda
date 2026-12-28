"""Защита ключа SQLCipher в контексте текущего пользователя Windows."""

_LABEL = "Sverka / SQLCipher / v1"
_ERROR = "Ключ базы недоступен. Проверьте профиль Windows и файл ключа."


class KeyProtectionError(RuntimeError):
    """Сообщение без содержимого ключа и подробностей системной ошибки."""


def protect(key: bytes) -> bytes:
    if not isinstance(key, bytes) or len(key) != 32:
        raise KeyProtectionError(_ERROR)
    try:
        from win32crypt import CryptProtectData
        from win32cryptcon import CRYPTPROTECT_UI_FORBIDDEN

        # Не задаём CRYPTPROTECT_LOCAL_MACHINE. Другим пользователям ПК ключ не выдаётся.
        return CryptProtectData(key, _LABEL, None, None, None, CRYPTPROTECT_UI_FORBIDDEN)
    except Exception:
        # Включает отсутствие pywin32, ошибки DLL и отказ DPAPI.
        raise KeyProtectionError(_ERROR) from None


def unprotect(blob: bytes) -> bytes:
    if not isinstance(blob, bytes) or not 0 < len(blob) <= 16_384:
        raise KeyProtectionError(_ERROR)
    try:
        from win32crypt import CryptUnprotectData
        from win32cryptcon import CRYPTPROTECT_UI_FORBIDDEN

        label, key = CryptUnprotectData(blob, None, None, None, CRYPTPROTECT_UI_FORBIDDEN)
    except Exception:
        raise KeyProtectionError(_ERROR) from None
    if label != _LABEL or not isinstance(key, bytes) or len(key) != 32:
        raise KeyProtectionError(_ERROR)
    return key
