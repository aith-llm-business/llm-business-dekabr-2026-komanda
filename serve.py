"""Локальный запуск того же API и интерфейса без сторонних библиотек."""
import argparse
import json
from pathlib import Path
import sys
from wsgiref.simple_server import make_server

SITE = Path(__file__).resolve().parent / "site"
sys.path.insert(0, str(SITE))
from api.review import app

FILES = {"/": ("index.html", "text/html"), "/styles.css": ("styles.css", "text/css"),
         "/app.js": ("app.js", "text/javascript")}
HEADERS = [(h["key"], h["value"]) for h in
           json.loads((SITE / "vercel.json").read_text())["headers"][0]["headers"]]


def serve(env, start_response):
    path = env["PATH_INFO"]
    if path == "/api/review":
        return app(env, start_response)
    if path not in FILES or env["REQUEST_METHOD"] != "GET":
        start_response("404 Not Found", [("Content-Type", "text/plain")])
        return [b"Not found"]
    filename, mime = FILES[path]
    body = (SITE / filename).read_bytes()
    start_response("200 OK", HEADERS + [("Content-Type", mime + "; charset=utf-8")])
    return [body]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18764)
    with make_server("127.0.0.1", parser.parse_args().port, serve) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
