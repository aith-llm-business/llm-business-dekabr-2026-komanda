"""Нативная сборка Linux x64 и macOS arm64/x64 из проверенных архивов."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from urllib.parse import quote
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
import runpy
VERSION = runpy.run_path(str(Path(__file__).resolve().parents[2] / "review/version.py"))["VERSION"]
MAC_MIN = "14.0"  # minos обоих нативных движков @node-llama-cpp
RELEASE = "20261215"
NODE = "24.15.0"
FONTS = "https://raw.githubusercontent.com/matplotlib/matplotlib/v3.10.8/lib/matplotlib/mpl-data/fonts/ttf/"
TARGETS = {
    ("Linux", "x86_64"): ("Linux-x64", "x86_64-unknown-linux-gnu", "linux-x64", "linux-x64",
        "a4077fcbc4043af06bde0e6739bacc660dcbacb52d39d0f69287031f6113d018",
        "472655581fb851559730c48763e0c9d3bc25975c59d518003fc0849d3e4ba0f6"),
    ("Darwin", "arm64"): ("macOS-Apple-Silicon", "aarch64-apple-darwin", "darwin-arm64", "mac-arm64-metal",
        "1484d8e95022ead98930a7adb668a33f318c23e99ac148b416d8b9c31f37fcd9",
        "372331b969779ab5d15b949884fc6eaf88d5afe87bde8ba881d6400b9100ffc4"),
    ("Darwin", "x86_64"): ("macOS-Intel", "x86_64-apple-darwin", "darwin-x64", "mac-x64",
        "addf05290dabf0e21a07d7e623529e5beda6df65d1e7b8d3118a04e5862be4c4",
        "ffd5ee293467927f3ee731a553eb88fd1f48cf74eebc2d74a6babe4af228673b"),
}
NAME, TRIPLE, NODE_ARCH, ENGINE, PY_HASH, NODE_HASH = TARGETS[platform.system(), platform.machine()]
MAC = sys.platform == "darwin"
FONT_HASHES = {
    "DejaVuSans.ttf": "3fdf69cabf06049ea70a00b5919340e2ce1e6d02b0cc3c4b44fb6801bd1e0d22",
    "DejaVuSans-Bold.ttf": "b184b89e3c1075f22f6b71575b6fc20d4972b3cfd3b23322ca6fd596dcaef167",
    "LICENSE_DEJAVU": "d75938dec098f06f0ac3c00853065d94f020be1c3c62ef1dc2975ba15b4d9b0e",
}


def run(*cmd, cwd=ROOT, **kwargs):
    subprocess.run(list(map(str, cmd)), check=True, cwd=cwd, **kwargs)


def sha(path, method="sha256"):
    h = hashlib.new(method)
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def acquire(cache, name, url, expected, method="sha256"):
    dest = cache / name
    if not dest.is_file():
        temp = dest.with_suffix(".partial")
        print("Получаем", name, flush=True)
        for attempt in range(3):
            try:
                with urlopen(url, timeout=100) as stream, temp.open("wb") as target:
                    if not stream.url.startswith("https://"):
                        raise ValueError(url)
                    shutil.copyfileobj(stream, target)
                if sha(temp, method) != expected:
                    raise ValueError("Нарушена целостность " + name)
                temp.replace(dest)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2)
    if sha(dest, method) != expected:
        raise ValueError("Неверная контрольная сумма " + name)
    return dest


def unpack(archive, dest, prefix=None):
    with tarfile.open(archive, "r:*") as stream:
        selected = (m for m in stream if prefix is None or m.name.startswith(prefix))
        stream.extractall(dest, members=selected, filter="data")


def runtime(cache, app):
    pyname = f"cpython-3.14.11+{RELEASE}-{TRIPLE}-install_only.tar.gz"
    node = f"node-v{NODE}-{NODE_ARCH}"
    archive = node + (".tar.gz" if MAC else ".tar.xz")
    py = acquire(cache, pyname,
        f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}/{quote(pyname)}", PY_HASH)
    js = acquire(cache, archive, f"https://nodejs.org/dist/v{NODE}/{archive}", NODE_HASH)
    work = cache.parent / ("build-tools-" + NAME)
    work.mkdir()
    unpack(py, work)
    rt = app / "runtime"
    (work / "python").rename(rt)
    unpack(js, work)
    shutil.copy2(work / node / "bin/node", rt / "bin/node")
    shutil.copyfile(work / node / "LICENSE", rt / "NODE-LICENSE.txt")
    python = rt / "bin/python3"
    run(python, "-I", "-B", "-m", "pip", "--disable-pip-version-check", "install",
        "--only-binary=:all:", "--no-compile", "--require-hashes", "--no-warn-script-location",
        "-r", HERE / "requirements.lock")
    run(python, "-I", "-B", "-m", "pip", "check")
    # Поставка не содержит менеджеров пакетов и путей окружения сборки.
    for entry in (rt / "bin").iterdir():
        if entry.name not in {"node", "python3", "python3.14", "python"}:
            entry.unlink()
    lib = rt / "lib/python3.14"
    shutil.copyfile(lib / "LICENSE.txt", rt / "LICENSE.txt")
    for folder in (lib / "site-packages/pip", lib / "ensurepip", rt / "include", lib / "test"):
        if folder.is_dir() and not folder.is_symlink() and folder.resolve().is_relative_to(rt):
            shutil.rmtree(folder)
    for folder in (lib / "site-packages").glob("pip-*.dist-info"):
        if folder.resolve().is_relative_to(rt):
            shutil.rmtree(folder)
    for item in rt.rglob("*.a"):
        item.unlink()
    return python, work / node / "bin"


def dependencies(cache, app, jsbin):
    env = dict(os.environ, PATH=str(jsbin) + os.pathsep + os.environ["PATH"])
    for folder in (ROOT, ROOT / "frontend"):
        args = ("--omit=optional",) if folder == ROOT else ()
        run(jsbin / "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", *args, cwd=folder, env=env)
    run(jsbin / "npm", "run", "build", cwd=ROOT / "frontend", env=env)
    # Не скачиваем варианты для CUDA и других аппаратных платформ.
    modules = app / "node_modules"
    skipped = shutil.ignore_patterns(".bin", ".package-lock.json", "*.map", "*.d.ts", "*.tsbuildinfo",
                                     "gitRelease.bundle", "templates", ".git", "_deps")
    shutil.copytree(ROOT / "node_modules", modules, ignore=skipped)
    key = "@node-llama-cpp/" + ENGINE
    pkg = json.loads((ROOT / "package-lock.json").read_bytes())["packages"]["node_modules/" + key]
    checksum = base64.b64decode(pkg["integrity"].removeprefix("sha512-")).hex()
    tar = acquire(cache, ENGINE + "-" + pkg["version"] + ".tgz", pkg["resolved"], checksum, "sha512")
    native = modules / key
    native.parent.mkdir(exist_ok=True)
    unpack(tar, native.parent)
    (native.parent / "package").rename(native)
    if not list(native.rglob("llama-addon.node")):
        raise RuntimeError("Движок не найден")
    run(app / "runtime/bin/node", "--input-type=module", "-e",
        'import {getLlama} from "node-llama-cpp"; console.log(typeof getLlama);', cwd=app)


def configure_mac_engine(app, engine):
    """Учебные замеры используют исходный worker. Настраиваем только его копию в .app."""
    worker = app / "review/worker.mjs"
    client = app / "review/llm.py"

    def replace(path, old, new, count=1):
        source = path.read_text("utf8")
        if source.count(old) != count:
            raise RuntimeError(f"Изменилась точка настройки в {path.name}")
        path.write_text(source.replace(old, new), "utf8")

    # Не перегружаем малые машины шестью потоками. Оставляем процессор
    # для интерфейса и обмена с моделью при наличии нескольких ядер.
    replace(worker, "const threads = Math.min(10,",
            "import {availableParallelism} from 'node:os';\n"
            "const threads = Math.min(10, Math.max(1, availableParallelism() - 1),")
    if engine == "mac-arm64-metal":
        replace(worker, "gpu: false, build: 'never'", "gpu: 'metal', build: 'never'")
        # У виртуального дисплея может быть Metal без аппаратного ускорителя.
        replace(worker, "const model = await llama.loadModel({modelPath: process.argv[2]});",
                "const devices = await llama.getGpuDeviceNames();\n"
                "const useGpu = devices.some(name => name && !/virtual|software/i.test(name));\n"
                "const model = await llama.loadModel({modelPath: process.argv[2],\n"
                "  ...(useGpu ? {} : {gpuLayers: 0})});")
    # Первичная загрузка GGUF и инициализация Metal предшествуют генерации.
    # Срок работы с документом в отдельном импортёре ограничен отдельно от модели.
    replace(worker, "AbortSignal.timeout(85000)", "AbortSignal.timeout(150000)", 2)
    for secs in (98, 100):
        replace(client, f"_responses.get(timeout={secs})", "_responses.get(timeout=210)")


def sources(app, cache):
    for pattern in ["run.py", "models.json", "package.json", "review/*.py", "review/*.mjs", "review/roles.json", "review/legal_data.json",
                    "review/tessdata/*.traineddata", "review/tessdata/LICENSE", "review/tessdata/README.md",
                    "examples/*.json", "frontend/dist/**/*", "evaluation/*.json", "evaluation/v*/**/*.json",
                    "evaluation/stage9/current-results.json", "evaluation/defense/combined-z.json", "evaluation/defense/metrics.json"]:
        for item in ROOT.glob(pattern):
            if item.is_file() and not item.name.endswith(".local.json"):
                dest = app / item.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, dest)
    for name in ("launcher.py", "desktop.py", "weights.py"):
        shutil.copyfile(HERE / name, app / name)
    if MAC:
        configure_mac_engine(app, ENGINE)
    (app / "fonts").mkdir()
    for name, digest in FONT_HASHES.items():
        shutil.copyfile(acquire(cache, name, FONTS + name, digest), app / "fonts" / name)
    sys.path.insert(0, str(ROOT / "packaging/windows"))
    from notices import write_notices
    write_notices(app, ROOT)
    (app / "version.txt").write_text(VERSION)
    for item in app.rglob("*"):
        if item.is_symlink() and not item.resolve().is_relative_to(app):
            raise ValueError("Ссылка за пределы пакета " + str(item))
        if (item.suffix.lower() in {".sqlite", ".sqlite3", ".keyring", ".dpapi", ".gguf", ".svb", ".key", ".db"}
                or item.name in {".env", ".git", "instance", ".npmrc", ".venv", "profile.txt"}):
            raise ValueError("Посторонние данные " + str(item))
        if item.suffix == ".pyc":
            item.unlink()
    for item in sorted(app.rglob("__pycache__"), reverse=True):
        if not any(item.iterdir()):
            item.rmdir()


def icon(path):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (1152, 1152))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((32, 192, 800, 1120), 192, fill="#87b8ff")
    draw.rounded_rectangle((256, 32, 1120, 992), 192, fill="#2857d6")
    for line in [[(14, 11), (28, 11)], [(14, 16), (21, 16)], [(17, 22), (20, 25), (28, 17)]]:
        points = [(x * 32, y * 32) for x, y in line]
        draw.line(points, fill="white", width=84, joint="curve")
        for x, y in points:
            draw.ellipse((x-42, y-42, x+42, y+42), fill="white")
    image.resize((1024, 1024), Image.Resampling.LANCZOS).save(path)


def linux(out, bundle, cache):
    runtime_file = acquire(cache, "runtime-x86_64",
        "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64",
        "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46")
    entry = bundle / "AppRun"
    entry.write_text('''#!/bin/sh
set -eu
unset PYTHONHOME PYTHONPATH TCL_LIBRARY TK_LIBRARY
cd "$(dirname "$0")/usr/sverka"
exec ./runtime/bin/python3 -I -B -X utf8 launcher.py "$@"
''')
    entry.chmod(0o755)
    (bundle / "sverka.desktop").write_text("""[Desktop Entry]
Type=Application
Name=Sverka
Name[ru]=Сверка
Comment[ru]=Проверка договоров
Icon=sverka
Exec=AppRun
Categories=Office;
Terminal=false
""")
    (bundle / ".DirIcon").symlink_to("sverka.png")
    sq = out / "payload.squashfs"
    run("mksquashfs", bundle, sq, "-noappend", "-no-progress", "-no-xattrs", "-all-root",
        "-comp", "zstd", "-Xcompression-level", "13", "-b", "1M", "-processors", "3")
    result = out / ("Sverka-" + NAME + ".AppImage")
    with result.open("xb") as dest:
        for path in (runtime_file, sq):
            with path.open("rb") as source:
                shutil.copyfileobj(source, dest)
    result.chmod(0o755)
    return result


def macos(out, bundle):
    # Нативный загрузчик Finder. Сертификат разработчика не используется.
    contents = bundle / "Contents"
    executable = contents / "MacOS/Sverka"
    executable.parent.mkdir()
    run("clang", "-O2", "-mmacosx-version-min=" + MAC_MIN, HERE / "start.c", "-o", executable)
    meta = dict(CFBundleName="Сверка", CFBundleDisplayName="Сверка",
                CFBundleIdentifier="ru.sverka.desktop", CFBundleExecutable="Sverka",
                CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION,
                CFBundlePackageType="APPL", CFBundleIconFile="Sverka.icns",
                NSHighResolutionCapable=True, LSMinimumSystemVersion=MAC_MIN,
                CFBundleDevelopmentRegion="ru", CFBundleLocalizations=["ru"])
    (contents / "Info.plist").write_bytes(plistlib.dumps(meta))
    run("codesign", "--force", "--sign", "-", "--timestamp=none", bundle)
    run("codesign", "--verify", "--strict", "--verbose=2", bundle)
    (bundle.parent / "Applications").symlink_to("/Applications", target_is_directory=True)
    result = out / ("Sverka-" + NAME + ".dmg")
    run("hdiutil", "create", "-volname", "Сверка", "-srcfolder", bundle.parent, "-format", "UDZO",
        "-fs", "HFS+", result)
    run("hdiutil", "verify", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--target", default=NAME, choices=[s[0] for s in TARGETS.values()])
    args = parser.parse_args()
    if args.target != NAME:
        raise RuntimeError("Нужна машина целевой архитектуры " + args.target)
    out = args.out.resolve()
    if out.is_relative_to(ROOT):
        raise RuntimeError("Каталог сборки должен быть вне проекта.")
    cache = out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    bundle = out / ("image/Сверка.app" if MAC else "Sverka.AppDir")
    app = bundle / ("Contents/Resources/app" if MAC else "usr/sverka")
    app.mkdir(parents=True)
    python, jsbin = runtime(cache, app)
    if MAC:
        # Обнаруживаем различия системных ограничений до долгой упаковки.
        run(python, "-I", "-B", "-X", "utf8", HERE / "check_import.py", ROOT)
    dependencies(cache, app, jsbin)
    sources(app, cache)
    if MAC and os.environ.get("GITHUB_ACTIONS") == "true":
        run(python, "-I", "-B", "-X", "utf8", HERE / "verify.py", app)
        run(app / "runtime/bin/node", HERE / "check_engine.mjs", app)
    picture = bundle / ("Contents/Resources/Sverka.icns" if MAC else "sverka.png")
    run(python, "-I", "-B", "-c",
        "import sys; sys.path.insert(0,sys.argv[1]); from build import icon; icon(sys.argv[2])", HERE, picture)
    result = macos(out, bundle) if MAC else linux(out, bundle, cache)
    print("Собрано", result.name, result.stat().st_size, sha(result), flush=True)


if __name__ == "__main__":
    main()
