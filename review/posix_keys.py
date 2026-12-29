"""Защита ключей SQLCipher системной связкой текущего пользователя macOS или Linux."""

from contextlib import ExitStack, closing, contextmanager
import ctypes as ct
from hashlib import sha256
import os
from pathlib import Path
import stat
import sys
import threading
import time
import unicodedata

from .windows_keys import KeyProtectionError

_SERVICE = "ru.sverka.desktop"
_ACCOUNT = "db-wrapping-key-v1"
_PREFIX = b"Sverka-SQLCipher-v1\0"
_ERROR = ("Для доступа к базе разблокируйте «Связку ключей» macOS и проверьте файл ключа."
          if sys.platform == "darwin" else
          "Для доступа к базе нужна разблокированная служба Secret Service и файл ключа. "
          "Проверьте системную связку ключей и сеанс D-Bus.")
_local = threading.local()


@contextmanager
def lock(name):
    """Реентерабельная блокировка инициализации между потоками и процессами."""
    import fcntl

    # Не оставляем служебные файлы в папке программы или рядом со снимками.
    folder = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "ru.sverka.locks"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Недоступен каталог блокировок хранилища.")
    if sys.platform == "darwin":
        name = unicodedata.normalize("NFC", name.casefold())
    target = folder / sha256(name.encode()).hexdigest()
    if not hasattr(_local, "held"):
        _local.held = set()
    if target in _local.held:
        yield
        return
    fd = os.open(target, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise PermissionError("Недоступен файл блокировки хранилища.")
        deadline = time.monotonic() + 30
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Хранилище уже открывается.") from None
                time.sleep(0.05)
        _local.held.add(target)
        try:
            yield
        finally:
            _local.held.remove(target)
    finally:
        os.close(fd)


def _linux(create):
    import secretstorage
    from cryptography.fernet import Fernet

    attrs = {"application": _SERVICE, "account": _ACCOUNT}
    with closing(secretstorage.dbus_init()) as bus:
        collection = secretstorage.get_default_collection(bus)
        if collection.is_locked() and collection.unlock():
            raise KeyProtectionError(_ERROR)
        entries = list(collection.search_items(attrs))
        if not entries and create:
            collection.create_item("Сверка • ключ хранилища", attrs, Fernet.generate_key(), replace=False)
            entries = list(collection.search_items(attrs))
        if len(entries) != 1 or entries[0].is_locked():
            raise KeyProtectionError(_ERROR)
        return entries[0].get_secret()


def _mac(create):
    """SecItemAdd никогда не заменяет существующий ключ. Данные не проходят через argv."""
    from cryptography.fernet import Fernet

    cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    security = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    ptr, index = ct.c_void_p, ct.c_ssize_t

    def native(lib, name, result, *args):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
        return fn

    string = native(cf, "CFStringCreateWithCString", ptr, ptr, ct.c_char_p, ct.c_uint32)
    data = native(cf, "CFDataCreate", ptr, ptr, ct.c_char_p, index)
    length = native(cf, "CFDataGetLength", index, ptr)
    raw = native(cf, "CFDataGetBytePtr", ptr, ptr)
    dictionary = native(cf, "CFDictionaryCreate", ptr, ptr, ct.POINTER(ptr), ct.POINTER(ptr), index, ptr, ptr)
    release = native(cf, "CFRelease", None, ptr)
    fetch = native(security, "SecItemCopyMatching", ct.c_int32, ptr, ct.POINTER(ptr))
    add = native(security, "SecItemAdd", ct.c_int32, ptr, ptr)

    def symbol(name):
        return ptr.in_dll(security, name).value

    with ExitStack() as cleanup:
        def owned(value):
            if not value:
                raise KeyProtectionError(_ERROR)
            cleanup.callback(release, value)
            return value

        def query(extra, value):
            # Словарь без callbacks. Все объекты удерживаются до выхода из ExitStack.
            fields = {
                "kSecClass": symbol("kSecClassGenericPassword"),
                "kSecAttrService": owned(string(None, _SERVICE.encode(), 0x08000100)),
                "kSecAttrAccount": owned(string(None, _ACCOUNT.encode(), 0x08000100)),
                extra: value,
            }
            array = ptr * len(fields)
            return owned(dictionary(None, array(*map(symbol, fields)), array(*fields.values()),
                                    len(fields), None, None))

        find = query("kSecReturnData", ptr.in_dll(cf, "kCFBooleanTrue").value)
        result = ptr()
        status = fetch(find, ct.byref(result))
        if status == -25300 and create:  # errSecItemNotFound
            key = Fernet.generate_key()
            new = query("kSecValueData", owned(data(None, key, len(key))))
            if add(new, None) not in (0, -25299):  # errSecDuplicateItem при одновременном запуске
                raise KeyProtectionError(_ERROR)
            status = fetch(find, ct.byref(result))
        if status != 0:
            raise KeyProtectionError(_ERROR)
        secret = owned(result.value)
        if length(secret) != 44:
            raise KeyProtectionError(_ERROR)
        return ct.string_at(raw(secret), 44)


def _master(create):
    # Защищаем в том числе первый запуск двух баз разными процессами.
    if sys.platform == "darwin":
        return _mac(create)
    if sys.platform == "linux":
        with lock("secret-service"):
            return _linux(create)
    raise KeyProtectionError(_ERROR)


def protect(key: bytes) -> bytes:
    try:
        from cryptography.fernet import Fernet

        if not isinstance(key, bytes) or len(key) != 32:
            raise KeyProtectionError(_ERROR)
        return Fernet(_master(True)).encrypt(_PREFIX + key)
    except Exception:
        raise KeyProtectionError(_ERROR) from None


def unprotect(blob: bytes) -> bytes:
    try:
        from cryptography.fernet import Fernet

        if not isinstance(blob, bytes) or not 0 < len(blob) <= 16_384:
            raise KeyProtectionError(_ERROR)
        message = Fernet(_master(False)).decrypt(blob)
        if not message.startswith(_PREFIX) or len(message) != len(_PREFIX) + 32:
            raise KeyProtectionError(_ERROR)
        return message[len(_PREFIX):]
    except Exception:
        raise KeyProtectionError(_ERROR) from None
