"""Офлайн-разметка фиксированного корпуса. Не читает ответы из evaluation/."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

DATA = Path(__file__).resolve().parents[1] / "site" / "data"
REVISION = "73de84e376489fd49310a37d4c790b26a959f3da"
MODEL = "qwen3.5-4b"
DOCUMENTS = ("contract", "template", "policy")


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def configure(source, runtime):
    """Можно повторно использовать веса и node_modules из другой локальной установки."""
    def git(*args):
        return subprocess.check_output(["git", "-C", str(source), *args]).strip()

    if git("rev-parse", "HEAD").decode() != REVISION or git(
        "status", "--porcelain", "--", "review", "models.json", "package-lock.json"
    ):
        raise SystemExit(f"Нужна чистая версия движка {REVISION}.")
    for filename in ("review/worker.mjs", "review/roles.json"):
        if (source / filename).read_bytes() != (runtime / filename).read_bytes():
            raise SystemExit(f"Версии {filename} не совпадают.")
    pkg = runtime / "node_modules" / "node-llama-cpp" / "package.json"
    if read(pkg)["version"] != read(source / "package.json")["dependencies"]["node-llama-cpp"]:
        raise SystemExit("Версия node-llama-cpp не совпадает с зафиксированной.")
    os.environ.update(SVERKA_MODEL=MODEL, SVERKA_THREADS="6")
    sys.path.insert(0, str(source))
    from review import llm
    llm.ROOT = runtime
    llm.WORKER = runtime / "review" / "worker.mjs"
    if not llm.available() or digest(llm.model_path(MODEL)) != llm.MODELS[MODEL]["sha256"]:
        raise SystemExit("Проверьте установку Node.js, размер и SHA-256 весов модели.")
    return llm


def annotate(llm, record):
    docs = {key: record[key] for key in DOCUMENTS}
    source = json.dumps(list(docs.values()), ensure_ascii=False).encode("utf-8")
    # Сделку исключаем из входа модели. Проверяем независимость на всех
    # бюджетах контекста, которые использует зафиксированная версия движка.
    changed = {**docs, "deal": {"amount": 1, "payment_days": 180, "acceptance_days": 2}}
    for budget in (5200, 2500, 1200):
        chosen = llm.select_lines(docs, budget)
        if any(llm.select_lines(item, budget) != chosen for item in (record, changed)):
            raise ValueError("Отбор строк зависит от параметров сделки.")
    hints = llm.extract(docs)
    stats = llm.diagnostics()
    if stats["model_id"] != MODEL or stats["reserve"]:
        raise ValueError("Использована другая модель.")
    if not hints or any(not text or text not in docs["contract"] for text in hints.values()):
        raise ValueError("Невозможно сопоставить цитаты с договором.")
    return {
        "sha256": hashlib.sha256(source).hexdigest(),
        "model": MODEL,
        "hints": dict(hints),
        "semantic": hints.semantic,
        "input_tokens": stats["tokens"],
        "output_tokens": stats["generated"],
        "selected_lines": stats["selected_lines"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="каталог версии sverka-team из инструкции")
    parser.add_argument("--runtime", type=Path, help="установка с весами и Node.js")
    parser.add_argument("--output", type=Path, required=True, help="новый JSON с указателями")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Укажите новый выходной файл для сравнения с предыдущим запуском.")
    llm = configure(args.source.resolve(), (args.runtime or args.source).resolve())
    results = {}
    try:
        for path in sorted(DATA.glob("[0-9][0-9].json")):
            results[path.stem] = annotate(llm, read(path))
            print(path.name, results[path.stem]["semantic"], flush=True)
    finally:
        llm.close()
    if set(results) != {f"{i:02}" for i in range(1, 7)}:
        raise ValueError("Нужны все шесть комплектов.")
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(results, out, ensure_ascii=False, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
