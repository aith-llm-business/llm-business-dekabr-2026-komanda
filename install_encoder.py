"""Установка фиксированной версии энкодера из публичного хранилища разработчика."""

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
from urllib.request import build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit

from review.semantics import FILES, REPO, REVISION, ROOT, model_file, verified_bytes


class ModelRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        host = dest.hostname or ""
        if dest.scheme != "https" or not (host == "huggingface.co" or host.endswith((".huggingface.co", ".hf.co"))):
            raise ValueError("Неожиданный адрес загрузки модели.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def install(name, check_only):
    path = model_file(name)
    if path.exists() or check_only:
        verified_bytes(name)
        return
    size, expected = FILES[name]
    url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
    ROOT.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=ROOT, suffix=".part", delete=False) as target:
        temp = Path(target.name)
    try:
        digest = hashlib.sha256()
        with build_opener(ModelRedirect()).open(url, timeout=60) as source, temp.open("wb") as target:
            while chunk := source.read(1024 * 1024):
                if target.tell() + len(chunk) > size:
                    raise ValueError("Превышен размер файла.")
                digest.update(chunk)
                target.write(chunk)
            if target.tell() != size or digest.hexdigest() != expected:
                raise ValueError("Контрольная сумма файла не совпадает.")
        os.rename(temp, path)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="проверить имеющиеся файлы без сети")
    args = parser.parse_args()
    for filename in FILES:
        try:
            install(filename, args.check)
        except (OSError, ValueError) as error:
            raise SystemExit(f"Не удалось подтвердить {filename} ({type(error).__name__}).") from None
        print("Проверено", filename)
