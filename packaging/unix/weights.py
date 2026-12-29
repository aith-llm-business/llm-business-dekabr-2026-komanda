"""Установка локальной модели из проверяемого файла. В сеть уходят только запросы весов."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import ssl
import stat
from urllib import request
from urllib.error import URLError

import certifi

BLOCK = 1024 * 1024


class SecureRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise RuntimeError("Для получения модели требуется HTTPS.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_path(path):
    if not os.path.lexists(path):
        return 0
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise RuntimeError("Проверьте права и тип файла модели.")
    return info.st_size


def _valid(path, spec, cancel):
    if _check_path(path) != spec["size"]:
        return False
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(BLOCK):
            if cancel.is_set():
                raise RuntimeError("Проверка модели остановлена.")
            sha.update(chunk)
    return sha.hexdigest() == spec["sha256"]


def _download(url, partial, received, size, progress, cancel):
    ctx = ssl.create_default_context(cafile=certifi.where())
    client = request.build_opener(SecureRedirect(), request.HTTPSHandler(context=ctx))
    headers = {"User-Agent": "Sverka/1.1", "Accept-Encoding": "identity"}
    if received:
        headers["Range"] = f"bytes={received}-"
    with client.open(request.Request(url, headers=headers), timeout=25) as response:
        if response.status == 200:
            received = 0
        elif (response.status != 206 or
              response.headers.get("Content-Range") != f"bytes {received}-{size-1}/{size}"):
            raise RuntimeError("Сервер вернул неполные данные. Повторите загрузку.")
        if shutil.disk_usage(partial.parent).free < size - received + 50_000_000:
            raise RuntimeError("Освободите место на диске для модели.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
        flags |= os.O_APPEND if received else os.O_TRUNC
        with os.fdopen(os.open(partial, flags, 0o600), "wb") as stream:
            while not cancel.is_set():
                data = response.read(BLOCK)
                if not data:
                    break
                received += len(data)
                if received > size:
                    raise RuntimeError("Размер модели отличается от ожидаемого.")
                stream.write(data)
                progress(received, size)
            stream.flush()
            os.fsync(stream.fileno())


def ensure(app: Path, data: Path, profile: str, progress, cancel):
    if profile == "rules":
        return
    if profile not in ("qwen3-1.7b", "qwen3.5-4b"):
        raise RuntimeError("Неизвестный режим проверки.")
    spec = json.loads((app / "models.json").read_bytes())[profile]
    directory = data / "models"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_uid != os.getuid():
        raise RuntimeError("Проверьте папку моделей.")
    directory.chmod(0o700)
    path = directory / (spec["name"] + "-Q4_K_M.gguf")
    partial = path.with_suffix(".gguf.part")
    if os.path.lexists(path):
        if not _valid(path, spec, cancel):
            raise RuntimeError("Файл модели повреждён. Переместите его из папки models и повторите загрузку.")
        return
    size = spec["size"]
    offset = _check_path(partial)
    if offset < size:
        url = f"https://huggingface.co/unsloth/{spec['name']}-GGUF/resolve/main/{path.name}?download=true"
        progress(offset, size)
        try:
            _download(url, partial, offset, size, progress, cancel)
        except (URLError, OSError, EOFError):
            raise RuntimeError("Загрузка прервана. Проверьте подключение и повторите попытку или выберите «Без модели».") from None
    if cancel.is_set():
        return
    if _check_path(partial) < size:
        raise RuntimeError("Получена только часть модели. Запустите загрузку ещё раз.")
    if not _valid(partial, spec, cancel):
        partial.unlink()
        raise RuntimeError("Контрольная сумма не совпала. Повторите загрузку.")
    os.link(partial, path, follow_symlinks=False)
    partial.unlink()
