"""Проверка стабильного выпуска по запросу. Код обновления не исполняется сервером."""
from hashlib import sha256
from http.client import HTTPException
import json
import platform
import re
import sys
import tempfile
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from flask import abort, jsonify, request, send_file

from .validation import _object
from .version import VERSION

REPO = "aith-llm-business/llm-business-dekabr-2026-komanda"
RELEASES = f"https://github.com/{REPO}/releases"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
MAX_SIZE = 480 * 1024 * 1024
MAX_INFO = 1024 * 1024
CHECK_INTERVAL = 60
DOWNLOAD_WINDOW = 600
_TAG = re.compile(r"v(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}", re.ASCII)
_NETWORK_ERRORS = (ValueError, TypeError, OSError, HTTPException, RecursionError)


def package():
    cpu = platform.machine().lower()
    if sys.platform == "win32" and cpu in ("amd64", "x86_64"):
        return "Sverka-Setup.exe", "Windows x64"
    if sys.platform == "darwin" and cpu in ("arm64", "x86_64"):
        if cpu == "arm64":
            return "Sverka-macOS-Apple-Silicon.dmg", "macOS Apple Silicon"
        return "Sverka-macOS-Intel.dmg", "macOS Intel"
    if sys.platform == "linux" and cpu in ("x86_64", "amd64"):
        return "Sverka-Linux-x64.AppImage", "Linux x64"
    return "", "Другие платформы"


def describe(data):
    if (not isinstance(data, dict) or data.get("draft") is not False or
            data.get("prerelease") is not False or not isinstance(data.get("tag_name"), str)
            or not _TAG.fullmatch(data["tag_name"]) or not isinstance(data.get("assets"), list)):
        raise ValueError("Некорректное описание выпуска")
    tag = data["tag_name"]
    name, system = package()
    newer = tuple(map(int, tag[1:].split("."))) > tuple(map(int, VERSION.split(".")))
    result = dict(current=VERSION, latest=tag[1:], available=newer, system=system,
                  page=f"{RELEASES}/tag/{tag}", asset=None)
    if not name or not newer:
        return result
    matches = [it for it in data["assets"] if isinstance(it, dict) and it.get("name") == name]
    if len(matches) == 1:
        item = matches[0]
        size, digest = item.get("size"), item.get("digest")
        if (type(size) is int and 0 < size <= MAX_SIZE and item.get("state") == "uploaded"
                and isinstance(digest, str) and re.fullmatch("sha256:[0-9a-f]{64}", digest)):
            result["asset"] = dict(name=name, size=size, sha256=digest[7:])
    return result


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.netloc not in {
            "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        } or req.full_url == LATEST:
            raise ValueError("Переход на неподтверждённый адрес")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url):
    request = Request(url, headers={"User-Agent": "Sverka-Updates", "Accept-Encoding": "identity"})
    response = build_opener(_Redirects()).open(request, timeout=15)
    if response.status != 200:
        response.close()
        raise ValueError("Ожидался полный ответ GitHub")
    return response


def latest():
    with _open(LATEST) as response:
        raw = response.read(MAX_INFO + 1)
    if len(raw) > MAX_INFO:
        raise ValueError("Размер описания выпуска")
    return describe(json.loads(raw))


def download(info, destination):
    asset = info["asset"]
    digest, length = sha256(), 0
    deadline = monotonic() + 300
    url = f"{RELEASES}/download/v{info['latest']}/{asset['name']}"
    with _open(url) as stream:
        declared_size = stream.headers.get("Content-Length")
        if declared_size is not None and int(declared_size) != asset["size"]:
            raise ValueError("Размер ответа не совпал с описанием выпуска")
        while chunk := stream.read(256 * 1024):
            length += len(chunk)
            if length > asset["size"] or monotonic() > deadline:
                raise ValueError("Превышен размер файла или время скачивания")
            digest.update(chunk)
            destination.write(chunk)
    if length != asset["size"] or digest.hexdigest() != asset["sha256"]:
        raise ValueError("Контрольная сумма не совпала")
    destination.seek(0)


def install(app):
    busy = Lock()
    cache = {}

    @app.get("/api/updates")
    def version_info():
        return jsonify(current=VERSION, system=package()[1], page=RELEASES)

    @app.post("/api/updates/check")
    def check_for_update():
        _object(request.get_json(), set())
        if not busy.acquire(blocking=False):
            abort(409, "Уже запущена проверка или загрузка обновления.")
        try:
            if not cache or monotonic() - cache["checked"] >= CHECK_INTERVAL:
                # После неудачной новой проверки старое разрешение на загрузку недействительно.
                cache.clear()
                cache["info"] = latest()
                cache["checked"] = monotonic()
            return jsonify(cache["info"])
        except _NETWORK_ERRORS:
            abort(502, "Не удалось получить сведения о выпуске с GitHub. Проверьте подключение и повторите позже.")
        finally:
            busy.release()

    @app.post("/api/updates/download")
    def get_installer():
        body = _object(request.get_json(), {"version", "sha256"})
        if not busy.acquire(blocking=False):
            abort(409, "Уже запущена проверка или загрузка обновления.")
        file = None
        try:
            info = cache.get("info")
            if (not info or not info["asset"] or body["version"] != info["latest"]
                    or body["sha256"] != info["asset"]["sha256"]
                    or monotonic() - cache["checked"] >= DOWNLOAD_WINDOW):
                abort(409, "Сначала проверьте наличие обновлений ещё раз.")
            file = tempfile.TemporaryFile()
            download(info, file)
            response = send_file(file, mimetype="application/octet-stream", as_attachment=True,
                                 download_name=info["asset"]["name"], conditional=False)
            response.content_length = info["asset"]["size"]
            file = None  # Файл закроется после отправки ответа.
            return response
        except _NETWORK_ERRORS:
            cache.clear()
            abort(502, "Загрузка прервана или файл не прошёл проверку. Установщик не сохранён.")
        finally:
            if file is not None:
                file.close()
            busy.release()
