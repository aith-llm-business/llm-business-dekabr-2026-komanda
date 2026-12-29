"""Проверка выпущенного EXE без регистрации и сетевых загрузок."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def verify(out, weights, mode):
    exe = out / "Sverka-Setup.exe"
    cases = ["rules"] if mode == "rules" else ["rules", "qwen3-1.7b", "qwen3.5-4b"]
    with zipfile.ZipFile(out / "payload.zip") as package:
        members = set(package.namelist())
        if len(members) != len(package.infolist()):
            raise ValueError("Повторяющиеся имена в поставке.")
        for path in members:
            file = Path(path)
            if (file.suffix.lower() in {".sqlite3", ".key", ".gguf", ".svb", ".dpapi", ".pem", ".db", ".pyc"}
                    or set(file.parts) & {"instance", ".venv", ".git", "..", "__pycache__"}
                    or file.name.startswith(".env") or file.is_absolute()):
                raise ValueError(path)
        for profile in cases:
            with tempfile.TemporaryDirectory(prefix="exe-", dir=out) as folder:
                target = Path(folder) / "Тест Сверки"
                work = target / "program"
                print(profile, "· распаковка и запуск сервера", flush=True)
                subprocess.run([exe, "--test-install", target, profile, weights], timeout=260, check=True)
                contents = set((work / "installed.txt").read_text("utf8").splitlines())
                expected = members | {"profile.txt"}
                actual = {f.relative_to(work).as_posix() for f in work.rglob("*") if f.is_file()}
                if contents != expected or actual != expected | {"installed.txt"}:
                    raise RuntimeError("Непредусмотренные файлы в установке.")
                if (work / "profile.txt").read_text("utf8") != profile:
                    raise RuntimeError("Выбран другой режим проверки.")
                for path in members:
                    disk_hash = hashlib.sha256((work / path).read_bytes()).digest()
                    if disk_hash != hashlib.sha256(package.read(path)).digest():
                        raise ValueError("Файл отличается от сборки " + path)
                if (target / "instance").exists():
                    raise RuntimeError("Пробная проверка не должна создавать рабочую базу.")
                if profile == "rules" and (target / "models").exists():
                    raise RuntimeError("Режим без модели затронул каталог весов.")
                subprocess.run([sys.executable, "-B", "-X", "utf8", HERE / "verify_runtime.py",
                                work, "--model", profile, "--weights", target / "models"],
                               check=True, timeout=330)
                print("OK", profile, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--weights", type=Path, default=ROOT / "models")
    cli.add_argument("--profiles", choices=["rules", "all"], default="rules")
    args = cli.parse_args()
    verify(args.out.resolve(), args.weights.resolve(), args.profiles)
