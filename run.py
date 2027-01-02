"""Локальный запуск. Пример добавляется только по явному запросу."""
import argparse
import json
import http.client
import getpass
import os
from pathlib import Path
import sys
import webbrowser
import time
import warnings

from waitress import create_server, wasyncore

from review.server import create_app, DIST, ROOT, _new_report
from review import llm, disputa, run_modes
from review.database import StorageError
from review.run_modes import WORK_DB, COURSE_DB, DEMO_DB, DEMO_COOKIE


def already_running(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/api/status")
        return connection.getresponse().getheader("X-Sverka") == "1"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def seed(app):
    """Добавить только первый учебный пример, не затрагивая существующую историю."""
    store = app.extensions["reports"]
    if store.empty_workspace():
        print("Подготовка примера для демонстрации…", flush=True)
        example = json.loads((ROOT / "examples" / "01-discrepancies.json").read_text(encoding="utf-8"))
        with app.app_context():
            report = _new_report({"inputs": example, "mode": "rules"})
        store.insert(report, None)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Сверка договоров")
    parser.add_argument("--port", type=int, help="Порт сервера (18741, для курса 18751, для демонстрации 18771)")
    parser.add_argument("--db", type=Path, help="Путь к отдельной базе проверок")
    parser.add_argument("--no-browser", action="store_true", help="Не открывать окно браузера")
    start = parser.add_mutually_exclusive_group()
    start.add_argument("--demo", action="store_true", help="Открыть отдельную базу и добавить пример, если она пуста")
    start.add_argument("--empty", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--closed-registration", action="store_true", help="Разрешить вход только существующим пользователям")
    start.add_argument("--course", action="store_true", help="Открыть отдельную базу и запросить ключ моделей Disputa")
    parser.add_argument("--stop", action="store_true", help="Остановить локальную Сверку на этом порту")
    args = parser.parse_args(argv)
    default_port = 18771 if args.demo else 18751 if args.course else 18741
    if args.port is None:
        args.port = default_port
    if not 1 <= args.port <= 65535:
        parser.error("Номер порта должен быть между 1 и 65535.")
    if not args.stop and args.port in (18741, 18751, 18771) and args.port != default_port:
        parser.error("Этот порт зарезервирован для другого режима. Запустите без --port.")
    if args.course:
        if args.db is not None:
            parser.error("Режим Disputa использует только отдельную базу. Запустите --course без --db.")
        args.db = COURSE_DB
    elif args.db and args.db.resolve().is_relative_to(COURSE_DB.parent.resolve()):
        parser.error("Эта папка предназначена для режима Disputa. Запустите без --db.")
    if args.demo:
        args.db = args.db or DEMO_DB
        if args.db.resolve() == WORK_DB.resolve():
            parser.error("Для демонстрации нужна отдельная база. Запустите --demo без --db.")
    return args


def _course_key():
    if not sys.stdin.isatty():
        raise SystemExit("Для скрытого ввода ключа откройте интерактивную консоль Windows.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass("Ключ моделей Disputa (ввод скрыт, Enter для локального режима) ")
    except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
        raise SystemExit("Скрытый ввод прерван или недоступен.") from None


def main(listener=None, stop_requested=None):
    args = parse_args()
    if listener is not None and listener.getsockname() != ("127.0.0.1", args.port):
        raise SystemExit("Для запуска нужен локальный сокет выбранного порта.")
    url = f"http://127.0.0.1:{args.port}/"
    marker = run_modes.INSTANCE / f"stop-{args.port}"
    if args.stop:
        if already_running(args.port):
            marker.touch()
            for _ in range(50):
                if not already_running(args.port):
                    return
                time.sleep(0.1)
            raise SystemExit("Сервер занят. Проверьте его состояние после окончания обработки.")
        return
    if listener is None and already_running(args.port):
        if args.db or args.no_browser or args.closed_registration or args.course:
            raise SystemExit("На этом порту уже работает «Сверка». Укажите другой порт.")
        print("Сверка уже запущена", url)
        webbrowser.open(url)
        return
    if not (DIST / "index.html").is_file():
        raise SystemExit("Выполните npm --prefix frontend run build в каталоге проекта.")
    key = os.environ.pop("DISPUTA_API_KEY", "").strip()
    if args.course and not key:
        key = _course_key()
    disputa.configure(key if args.course else "")
    del key
    try:
        app = create_app(args.db, allow_course=args.course, closed_registration=args.closed_registration)
    except StorageError as error:
        raise SystemExit(str(error)) from error
    if args.demo:
        # В браузере cookie одного хоста разделяются между портами. Репетиция
        # не должна заменить cookie рабочего приложения.
        app.config["SVERKA_SESSION_COOKIE"] = DEMO_COOKIE
    channels = {}
    try:
        bind = {"sockets": [listener]} if listener is not None else {"host": "127.0.0.1", "port": args.port}
        server = create_server(app, map=channels, **bind, threads=4,
                               max_request_body_size=51 * 1024 * 1024, inbuf_overflow=51 * 1024 * 1024,
                               connection_limit=24, channel_timeout=90, max_request_header_size=32_768)
    except OSError:
        raise SystemExit("Не удалось занять порт. Попробуйте другой через --port.")
    marker.parent.mkdir(exist_ok=True)
    marker.unlink(missing_ok=True)
    automatic_backups = app.extensions["automatic_backups"]
    try:
        if args.demo:
            seed(app)
        automatic_backups.start()
        print(f"Сверка открыта по адресу {url}\nДля остановки нажмите Ctrl+C.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        # Останавливаем сокеты из того же потока, который их опрашивает.
        while channels and not marker.exists() and not (stop_requested and stop_requested.is_set()):
            wasyncore.loop(map=channels, timeout=0.25, count=1)
    except KeyboardInterrupt:
        pass
    finally:
        disputa.configure("")
        marker.unlink(missing_ok=True)
        automatic_backups.stop()
        server.task_dispatcher.shutdown(timeout=6)
        wasyncore.close_all(channels)
        llm.close()


if __name__ == "__main__":
    main()
