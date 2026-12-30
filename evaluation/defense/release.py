"""Воспроизведение повторной сверки Y и Z на исходниках выпуска 1.1.0."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


BASE = Path(__file__).resolve().parent
# ZIP содержит только SOURCE из 32c9391, в порядке обоих журналов confirmed-z.
# Проверяем все байты, включая имена и границы файлов, до распаковки и импорта.
ARCHIVE_SHA256 = "fee0dd0cfa2bb9d250b68398719efcfc0103839db152c809ce41c9d161e57d9e"
CONFIRMED = (("qwen3-1.7b", "confirmed-z-1.7b.json"), ("qwen3.5-4b", "confirmed-z-4b.json"))


def snapshot(base=BASE):
    raw = (base / "release-code.zip").read_bytes()
    if sha256(raw).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Нарушена целостность архива исходников выпуска 1.1.0")
    with ZipFile(BytesIO(raw)) as archive:
        files = {path: archive.read(path) for path in archive.namelist()}
    signature = sha256(b"".join(files.values())).hexdigest()
    models = json.loads(files["models.json"])
    for model, path in CONFIRMED:
        log = json.loads((base / path).read_bytes())
        cfg = log["configuration"]
        if not log["complete"] or cfg["model_sha256"] != {model: models[model]["sha256"]}:
            raise ValueError(f"{path} — не подтверждён прогон нужной модели")
        if cfg["source_files"] != list(files) or cfg["code_sha256"] != signature:
            raise ValueError(f"{path} — исходники не совпадают со снимком выпуска 1.1.0")
    return files, signature


def reproduce():
    # Отдельный интерпретатор исключает смешение уже импортированных правил
    # текущей версии с историческими модулями и кэшем Python.
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", __file__],
        capture_output=True, encoding="utf-8", check=False,
    )
    if result.returncode:
        raise ValueError("Не удалось воспроизвести выпуск 1.1.0. " + result.stderr.strip())
    return json.loads(result.stdout)


def _historical_run():
    files, signature = snapshot()
    scratch = BASE.parent / ".runs"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch) as directory:
        root = Path(directory).resolve()
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(content)
        # Из проекта берём журналы, проверяющий код и служебные зависимости
        # Flask. Все модули из списка SOURCE должны загрузиться из снимка.
        sys.path[:0] = [str(root), str(BASE.parents[1])]
        import review
        review.__path__.insert(0, str(root / "review"))
        from evaluation.defense import score

        if score.ROOT != root or list(score.SOURCE) != list(files):
            raise ValueError("Неверный список исходников повторной сверки")
        for path in files:
            if path.endswith(".py"):
                module = sys.modules[path[:-3].replace("/", ".")]
                if Path(module.__file__).resolve() != root / path:
                    raise ValueError(f"Модуль {path} загружен из другой версии")
        report = score._calculate()
        if report["release_sha256"] != signature:
            raise ValueError("Изменились исходники выпуска во время пересчёта")
        return report


if __name__ == "__main__":
    os.environ.pop("DISPUTA_API_KEY", None)
    os.environ["SVERKA_ENCODER"] = "off"
    print(json.dumps(_historical_run(), ensure_ascii=False))
