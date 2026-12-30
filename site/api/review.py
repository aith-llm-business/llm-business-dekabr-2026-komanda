"""Одна WSGI-функция без сеансов и записи на диск."""
from http import HTTPStatus
import json

from sverka.service import DOCUMENTS, InputError, review


def dispatch(env):
    if env["REQUEST_METHOD"] == "GET":
        return 200, {"documents": list(DOCUMENTS.values())}
    if env["REQUEST_METHOD"] != "POST":
        return 405, {"error": "Поддерживаются только GET и POST."}
    if env.get("CONTENT_TYPE", "").split(";")[0].strip().lower() != "application/json":
        return 415, {"error": "Нужны параметры в формате JSON."}
    try:
        size = int(env.get("CONTENT_LENGTH") or "0")
        if not 0 < size <= 1024:
            return 413, {"error": "Передайте только номер комплекта и три параметра."}
        payload = json.loads(env["wsgi.input"].read(size).decode("utf-8"))
    except (ValueError, RecursionError):
        return 400, {"error": "Не удалось прочитать параметры сделки."}
    try:
        return 200, review(payload)
    except InputError as error:
        return 400, {"error": str(error)}
    except Exception:
        # При недоступной разметке нельзя выпускать пустой «чистый» протокол.
        return 503, {"error": "Не удалось проверить комплект. Повторите попытку позднее."}


def app(environ, start_response):
    status, data = dispatch(environ)
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    headers = [("Content-Type", "application/json; charset=utf-8"),
               ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
               ("X-Content-Type-Options", "nosniff")]
    if status == 405:
        headers.append(("Allow", "GET, POST"))
    start_response(f"{status} {HTTPStatus(status).phrase}", headers)
    return [body]
