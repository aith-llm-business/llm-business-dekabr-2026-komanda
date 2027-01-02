"""Проверка содержимого сборки в изолированном процессе без пользовательской базы."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def require(value, message):
    if not value:
        raise RuntimeError(message)


def verify(program, model, weights):
    if Path(sys.executable).resolve().parent != program / "runtime" or not sys.flags.dont_write_bytecode:
        raise RuntimeError("Нужен встроенный Python сборки в режиме -B.")
    sys.path.insert(0, str(program))
    import desktop
    from review import documents, isolated_import, llm
    from review.server import _new_report

    require(desktop.APP == program, "Подключена другая копия программы.")
    import runpy
    runpy.run_path(str(ROOT / "packaging/check_ocr.py"))["check"]()
    folder = next((ROOT / "Тестовые документы").glob("01. */M01"))
    data = {"title": "Договор M01", "deal": {"amount": 56250, "payment_days": 15, "acceptance_days": 5}}
    for ext in ("docx", "pdf"):
        for stem, field in (("01 Договор", "contract"), ("02 Шаблон", "template"), ("03 Регламент", "policy")):
            path = folder / f"{stem}.{ext}"
            raw = path.read_bytes()
            text = isolated_import.read_document(path.name, raw)
            require(len(text) > 100, f"Неполный импорт {path.name}.")
            if ext == "docx":
                data[field] = text
            elif field == "contract":
                options = {"digest": sha256(text.strip().encode()).hexdigest(), "page": 1, "quotes": ["услуг"]}
                image = isolated_import._run(json.dumps(options).encode() + b"\n" + raw)
                require(image.startswith(b"1\n\x89PNG\r\n\x1a\n"), "Не удалось показать PDF.")
            print(f"{path.name} — {len(text)} символов.", flush=True)

    # Используем только одноразовую базу в каталоге, выделенном родителем.
    from secrets import token_urlsafe
    from review.server import create_app
    with tempfile.TemporaryDirectory(prefix="storage-") as directory:
        db = Path(directory) / "check.sqlite3"
        app = create_app(db)
        app.config["TESTING"] = True
        client = app.test_client()
        with client.get("/") as index:
            require(index.status_code == 200 and b"<html" in index.data, "Не отдался интерфейс.")
        require(client.get("/api/auth/session").json["user"] is None, "В базе уже есть пользователь.")
        login = {"email": "sverka@example.test", "password": token_urlsafe(16)}
        account = client.post("/api/auth/register", json=dict(login, name="Сотрудник"))
        require(account.status_code == 201, "Ошибка при регистрации.")
        outcome = client.post("/api/reports", json={"inputs": data, "mode": "rules"})
        require(outcome.status_code in {200, 201}, f"Ошибка API проверки {outcome.status_code}.")
        require(client.post("/api/auth/logout", json={}).status_code == 200, "Сеанс не завершён.")
        require(client.get("/api/reports").status_code == 401, "После выхода остался доступ к истории.")
        client = create_app(db).test_client()
        require(client.post("/api/auth/login", json=login).status_code == 200, "Ошибка входа после перезапуска.")
        require("Договор M01" in str(client.get("/api/reports").json), "История не восстановлена.")
        print("Регистрация, проверка, выход, повторный вход и история — OK.", flush=True)

    report = _new_report({"inputs": data, "mode": "rules"})
    require(report["mode"] == "rules" and not report["findings"], "Не совпал эталон M01.")
    for save, magic in ((documents.make_pdf, b"%PDF-"), (documents.make_docx, b"PK")):
        exported = save(report)
        require(exported.startswith(magic), "Неверный формат экспорта.")
        print(f"{save.__name__} — {len(exported)} байт.", flush=True)

    if model == "rules":
        require(not llm.available(), "Выбраны правила, но модель включена.")
        return
    # Меняем только источник весов. Сборка читает файл без копирования в каталог установки.
    spec = llm.MODELS[model]
    expected = weights / (spec["name"] + "-Q4_K_M.gguf")
    with expected.open("rb") as stream:
        import hashlib
        require(hashlib.file_digest(stream, "sha256").hexdigest() == spec["sha256"],
                "Контрольная сумма модели отличается.")
    if not (program / "profile.txt").is_file():
        llm.model_path = lambda name: weights / (llm.MODELS[name]["name"] + "-Q4_K_M.gguf")
    else:
        require(llm.model_path(model).resolve() == expected.resolve(), "Некорректный путь к модели.")
    require(llm.available() and llm.active_id() == model, "Модель недоступна.")
    try:
        report = _new_report({"inputs": data, "mode": "llm"})
        require(report["mode"] == "llm" and report["hints"], "Нет ответа модели, включились правила.")
        stats = report["local_model"]
        require(stats["model_id"] == model and not stats["reserve"] and stats["generated"] > 0,
                "Не подтверждена генерация выбранной моделью.")
        print(f"{model} на CPU — {stats['tokens']} входных и {stats['generated']} выходных токенов, "
              f"{report['duration_ms']} мс. Найдено замечаний — {len(report['findings'])}.")
    finally:
        llm.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path, help="Собранный каталог payload или установленный program")
    parser.add_argument("--model", default="qwen3-1.7b", choices=["rules", "qwen3-1.7b", "qwen3.5-4b"])
    parser.add_argument("--weights", type=Path, default=ROOT / "models", help="Каталог проверенных локальных GGUF")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    program = args.program.resolve()
    weights = args.weights.resolve()
    if args.child:
        verify(program, args.model, weights)
        return
    with tempfile.TemporaryDirectory(prefix="sverka-qa-") as directory:
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "ComSpec", "NUMBER_OF_PROCESSORS")
               if key in os.environ}
        env.update({key: directory for key in ("TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME")})
        env["SVERKA_MODEL"] = args.model
        env["SVERKA_ENCODER"] = "off"
        subprocess.run([program / "runtime/python.exe", "-I", "-B", "-X", "utf8", Path(__file__).resolve(),
                        program, "--model", args.model, "--weights", weights, "--child"],
                       check=True, env=env, cwd=directory, timeout=220)


if __name__ == "__main__":
    main()
