"""Изолированное хранилище для теста интерфейса. Запуск из browser.mjs."""
from pathlib import Path
import sys
import tempfile
import threading

from waitress import create_server, wasyncore

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from review import llm
from review.server import create_app


def main():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "qa.sqlite3"
        closed = "--closed" in sys.argv
        if closed:
            result = create_app(path).test_client().post("/api/auth/register", json={
                "name":"Тестовый сотрудник", "email":"demo@example.test", "password":"Synthetic-test-418"
            })
            assert result.status_code == 201
        app = create_app(path, closed_registration=closed)
        channels = {}
        server = create_server(app, map=channels, host="127.0.0.1", port=0, threads=4)
        stop = threading.Event()

        def wait_for_parent():
            sys.stdin.read()
            stop.set()

        threading.Thread(target=wait_for_parent, daemon=True).start()
        print(server.effective_port, flush=True)
        try:
            while not stop.is_set():
                wasyncore.loop(map=channels, timeout=0.25, count=1)
        finally:
            server.task_dispatcher.shutdown()
            wasyncore.close_all(channels)
            llm.close()


if __name__ == "__main__":
    main()
