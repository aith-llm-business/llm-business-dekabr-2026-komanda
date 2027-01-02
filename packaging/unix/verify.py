"""Проверка распакованного приложения в CI с одноразовой базой и системной связкой."""

import argparse
from contextlib import closing
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path
import re
import secrets
import sys
import tempfile
from threading import Event
from time import sleep
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
TITLE = "Договор M01"
EMAIL = "sverka-check@example.test"
LIGHT = "qwen3-1.7b"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_ui(client, with_model):
    with client.get("/") as page:
        html = page.get_data(as_text=True)
        require(page.status_code == 200 and "Сверка" in html, "Не отдался интерфейс.")
        files = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
    for extension in (".js", ".css"):
        require(any(f.endswith(extension) for f in files), f"Нет ресурсов {extension}.")
    for path in files:
        with client.get(path) as asset:
            require(asset.status_code == 200 and asset.data, f"Нет файла {path}.")
    status = client.get("/api/status")
    require(status.headers.get("X-Sverka") == "1" and status.json["model"] is with_model,
            "Не совпадает профиль сервера.")
    require(client.get("/api/auth/session").json["user"] is None, "В новой базе уже есть сеанс.")


def inputs(client):
    from review import isolated_import
    run_worker = isolated_import._run_posix

    def trace_worker(payload):
        # Диагностика только для комплекта M01 в изолированном тесте.
        try:
            return run_worker(payload)
        except Exception:
            traceback.print_exc()
            raise

    folder = next((ROOT / "Тестовые документы").glob("01. */M01"))
    data = {"title": TITLE, "deal": {"amount": 56250, "payment_days": 15, "acceptance_days": 5}}
    for ext in ("docx", "pdf"):
        for stem, field in (("01 Договор", "contract"), ("02 Шаблон", "template"), ("03 Регламент", "policy")):
            path = folder / f"{stem}.{ext}"
            raw = path.read_bytes()
            with patch.object(isolated_import, "_run_posix", trace_worker):
                result = client.post("/api/import", data={"file": (BytesIO(raw), path.name)})
            if result.status_code != 200:
                raise RuntimeError(f"Ошибка импорта {path.name} ({result.status_code}): {result.get_json(silent=True)}")
            text = result.json["text"]
            require(len(text) > 100, f"Неполный импорт {path.name}.")
            if ext == "docx":
                data[field] = text
            elif field == "contract":
                options = {"digest": sha256(text.strip().encode()).hexdigest(), "page": 1, "quotes": ["услуг"]}
                image = isolated_import._run(json.dumps(options).encode() + b"\n" + raw)
                require(image.startswith(b"1\n\x89PNG\r\n\x1a\n"), "Не удалось показать PDF.")
    print("M01 · импорт трёх DOCX и трёх PDF, предпросмотр PDF — OK.", flush=True)
    return data


def check_export(client, report_id):
    from docx import Document
    from pypdf import PdfReader
    for fmt in ("pdf", "docx"):
        with client.get(f"/api/reports/{report_id}/export/{fmt}") as response:
            require(response.status_code == 200, f"Ошибка экспорта {fmt}.")
            doc = BytesIO(response.data)
            if fmt == "pdf":
                text = PdfReader(doc).pages[0].extract_text()
            else:
                text = "\n".join(p.text for p in Document(doc).paragraphs)
            require(TITLE in text, f"Не читается заголовок {fmt} на русском языке.")
    print("Экспорт PDF и DOCX с кириллицей — OK.", flush=True)


def check_storage(db):
    from review import database
    with closing(database.connect(db)) as conn:
        require(conn.execute("PRAGMA cipher_version").fetchone()[0], "Нет SQLCipher.")
        database._check(conn)
    for file in (db, database.key_path(db)):
        require(not file.is_symlink() and not file.stat().st_mode & 0o077, "Нет изоляции файлов базы.")
        raw = file.read_bytes()
        require(not raw.startswith(b"SQLite format 3\0") and TITLE.encode() not in raw and EMAIL.encode() not in raw,
                "Открытые данные в файлах базы.")
    print("SQLCipher, проверка страниц и личные права на файлы — OK.", flush=True)


def verify(data_dir, weights):
    from review import llm, run_modes
    from review.server import create_app
    db = run_modes.WORK_DB
    require(db == data_dir / "instance" / "reviews.sqlite3" and not db.exists(), "Нужна новая база.")
    if weights:
        spec = llm.MODELS[LIGHT]
        path = llm.model_path(LIGHT)
        require(path.resolve() == weights / (spec["name"] + "-Q4_K_M.gguf"), "Неверная модель.")
        with path.open("rb") as f:
            require(file_digest(f, "sha256").hexdigest() == spec["sha256"], "Неверная сумма GGUF.")
    app = create_app(db)
    app.config["TESTING"] = True
    client = app.test_client()
    check_ui(client, weights is not None)
    login = {"email": EMAIL, "password": secrets.token_urlsafe(16)}
    account = client.post("/api/auth/register", json=dict(login, name="Сотрудник"))
    require(account.status_code == 201, "Ошибка при регистрации.")
    require(client.get("/api/disputa").json["configured"] is False, "Включён внешний API.")
    data = inputs(client)
    created = client.post("/api/reports", json={"inputs": data, "mode": "rules"})
    require(created.status_code == 201, "Не сохранился отчёт.")
    report = created.json
    require(report["mode"] == "rules" and not report["findings"], "Не совпал эталон M01.")
    check_export(client, report["id"])
    require(client.post("/api/auth/logout", json={}).status_code == 200, "Сеанс не завершён.")
    require(client.get("/api/reports").status_code == 401, "После выхода остался доступ к истории.")
    check_storage(db)
    client = create_app(db).test_client()
    require(client.post("/api/auth/login", json=login).status_code == 200, "Ошибка входа после перезапуска.")
    require(TITLE in str(client.get("/api/reports").json), "История не восстановлена.")
    print("Интерфейс, регистрация, отчёт, выход, повторный вход и история — OK.", flush=True)
    if weights:
        try:
            response = client.post("/api/reports", json={"inputs": data, "mode": "llm"})
            require(response.status_code == 201, "Ошибка проверки с ИИ.")
            actual = response.json
            require(actual["mode"] == "llm" and actual["hints"], "Нет ответа модели, включились правила.")
            stats = actual["local_model"]
            require(stats["model_id"] == LIGHT and not stats["reserve"] and stats["generated"] > 0,
                    "Не подтверждена генерация выбранной моделью.")
            print(f"{LIGHT} · {stats['generated']} выходных токенов за {actual['duration_ms']} мс.", flush=True)
        finally:
            llm.close()


def fetch_for_test(program, folder):
    from weights import ensure

    for attempt in range(3):
        try:
            ensure(program, folder, LIGHT, lambda *_: None, Event())
            return (folder / "models").resolve(strict=True)
        except RuntimeError as error:
            if not str(error).startswith(("Загрузка прервана.", "Получена только часть модели.")):
                raise
            if attempt < 2:
                sleep(3)
    print("::warning::Источник весов недоступен. Генерация Qwen не проверена.", flush=True)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    model = parser.add_mutually_exclusive_group()
    model.add_argument("--weights", type=Path, help="Каталог с файлом Qwen3-1.7B-Q4_K_M.gguf.")
    model.add_argument("--fetch-model", action="store_true", help="Загрузить Qwen3 1.7B во временный каталог.")
    args = parser.parse_args()
    program = args.program.resolve(strict=True)
    expected = (program / "runtime/bin/python3").resolve(strict=True)
    require(Path(sys.executable).resolve() == expected and sys.flags.isolated and sys.flags.dont_write_bytecode,
            "Запустите проверку встроенным Python с параметрами -I -B.")
    sys.path.insert(0, str(program))
    import desktop
    require(desktop.APP == program, "Подключена другая копия программы.")
    import runpy
    runpy.run_path(str(ROOT / "packaging/check_ocr.py"))["check"]()
    weights = args.weights.resolve(strict=True) if args.weights else None
    with tempfile.TemporaryDirectory(prefix="sverka-verification-") as folder:
        data_dir = Path(folder).resolve()
        if weights:
            (data_dir / "models").symlink_to(weights, target_is_directory=True)
        elif args.fetch_model:
            weights = fetch_for_test(program, data_dir)
        desktop.configure(data_dir, LIGHT if weights else "rules")
        verify(data_dir, weights)


if __name__ == "__main__":
    main()
