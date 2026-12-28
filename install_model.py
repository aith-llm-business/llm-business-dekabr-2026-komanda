"""Загрузка весов для Сверки с докачкой. В рабочем приложении сеть не требуется."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent
MODELS = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))
CHUNK = 8 * 1024**2


def hash_file(path):
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install(key, folder=ROOT / "models", workers=8):
    spec = MODELS[key]
    folder.mkdir(exist_ok=True)
    file = folder / (spec["name"] + "-Q4_K_M.gguf")
    if file.exists():
        if hash_file(file) != spec["sha256"]:
            raise ValueError(f"Контрольная сумма {file.name} не совпала. Переместите этот файл перед переустановкой.")
        print("Проверено", file.name)
        return
    url = f'https://huggingface.co/unsloth/{spec["name"]}-GGUF/resolve/main/{file.name}?download=true'
    parts = folder / (file.name + ".ranges")
    parts.mkdir(exist_ok=True)
    starts = range(0, spec["size"], CHUNK)

    def transfer(offset):
        dest = parts / str(offset)
        length = min(spec["size"] - offset, CHUNK)
        if dest.is_file() and dest.stat().st_size == length:
            return
        with tempfile.NamedTemporaryFile(dir=parts, delete=False, suffix=".download") as handle:
            incoming = Path(handle.name)
        try:
            for attempt in range(5):
                result = subprocess.run([
                    "curl.exe" if os.name == "nt" else "curl", "--proto", "=https", "--proto-redir", "=https",
                    "-sSLf", "--max-time", "180", "--connect-timeout", "20",
                    "--range", f"{offset}-{offset + length - 1}", "--output", str(incoming),
                    "--write-out", "%{response_code}", url,
                ], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if (not result.returncode and result.stdout == b"206" and incoming.stat().st_size == length):
                    incoming.replace(dest)
                    return
                time.sleep(2**attempt)
            raise RuntimeError(f"Обрыв при загрузке {file.name} с позиции {offset}. Повторите команду для докачки.")
        finally:
            incoming.unlink(missing_ok=True)

    print("Получение", file.name, flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for done, _ in enumerate(pool.map(transfer, starts), 1):
            if done % 20 == 0:
                print(f"{done} / {len(starts)}", flush=True)

    with tempfile.NamedTemporaryFile(dir=folder, delete=False, suffix=".assembling") as stream:
        tmp = Path(stream.name)
        digest = sha256()
        for start in starts:
            block = (parts / str(start)).read_bytes()
            digest.update(block)
            stream.write(block)
    try:
        if digest.hexdigest() != spec["sha256"]:
            raise ValueError(f"Неверная сумма SHA-256. Переместите {parts.name} и повторите загрузку.")
        tmp.replace(file)
    finally:
        tmp.unlink(missing_ok=True)
    for start in starts:
        (parts / str(start)).unlink(missing_ok=True)
    if not any(parts.iterdir()):
        parts.rmdir()
    print("Проверено", file.name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Скачать проверенные веса для локального режима")
    parser.add_argument("models", nargs="+", choices=list(MODELS))
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 13))
    args = parser.parse_args()
    for model in args.models:
        install(model, workers=args.workers)
