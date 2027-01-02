"""Сводка компонентов установленной сборки. Только локальные файлы пакетов."""
from __future__ import annotations

from email.parser import BytesParser
import json
from pathlib import Path
from urllib.parse import quote


# Пакеты интерфейса уже собраны в JS и CSS. Vite добавляет вспомогательный
# код в выходные модули. Тестовые средства Playwright в приложение не входят.
UI = ("@fontsource-variable/inter", "lucide-react", "react", "react-dom", "scheduler", "vite")
LEGAL = ("license", "licence", "copying", "notice", "copyright", "ofl", "authors")
BAR = "─" * 72


def _read(file: Path) -> str:
    data = file.read_bytes()
    try:
        return data.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return data.decode("latin-1").strip()


def _licenses(folder: Path) -> list[Path]:
    result = []
    for path in folder.iterdir():
        if path.is_file() and path.name.casefold().startswith(LEGAL):
            result.append(path)
        if path.is_dir() and path.name.casefold() in {"licenses", "licences"}:
            result.extend(p for p in path.rglob("*") if p.is_file())
    return sorted(result, key=lambda p: p.as_posix().casefold())


def _section(name, version, license_id, address, folder, documents):
    lines = [BAR, f"{name}   {version}", address]
    if license_id and len(license_id) <= 150 and "\n" not in license_id:
        lines.append("Лицензия по данным пакета — " + license_id)
    if not documents:
        lines.append("Условия использования приведены в описании и исходном коде пакета.")
    for path in documents:
        if path.suffix.casefold() in {".docx", ".rtf", ".pdf"}:
            lines.append("Документ поставщика — " + path.relative_to(folder).as_posix())
            continue
        body = _read(path)
        if name == "vite":
            body = body.partition("# Licenses of bundled dependencies")[0].strip()
        lines.extend(["", path.relative_to(folder).as_posix(), body])
    return "\n".join(lines)


def _python(site: Path):
    infos = sorted(site.glob("*.dist-info"), key=lambda p: p.name.casefold())
    if not infos:
        raise ValueError("Для перечня компонентов Python нужны каталоги dist-info.")
    for info in infos:
        meta = BytesParser().parsebytes((info / "METADATA").read_bytes(), headersonly=True)
        name, version = str(meta["Name"]), str(meta["Version"])
        license_id = meta.get("License-Expression") or meta.get("License")
        # У pypdfium2 дерево licenses включает PDFium и зависимости сборки.
        docs = _licenses(info)
        if name.lower() == "reportlab":
            fonts = site / "reportlab" / "fonts"
            docs.extend(sorted(fonts.glob("*-license.txt")))
            docs.extend(sorted(fonts.glob("*-copying*.txt")))
        yield _section(name, version, license_id,
                       f"https://pypi.org/project/{quote(name)}/{quote(version)}/", site, docs)


def _modules(modules: Path):
    # Учитываем также вложенные версии, пропускаем каталоги инструментов npm.
    for folder in sorted(modules.iterdir(), key=lambda p: p.name.casefold()):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        if folder.name.startswith("@"):
            yield from _modules(folder)
            continue
        if (folder / "package.json").is_file():
            yield folder
        if (folder / "node_modules").is_dir():
            yield from _modules(folder / "node_modules")


def _npm(package: Path, source: Path):
    meta = json.loads((package / "package.json").read_bytes())
    name, version = meta["name"], meta["version"]
    docs = _licenses(package)
    if not docs and source != package and (source / "package.json").is_file():
        original = json.loads((source / "package.json").read_bytes())
        if (original["name"], original["version"]) == (name, version):
            package, docs = source, _licenses(source)
    license_id = meta.get("license")
    if isinstance(license_id, dict):
        license_id = license_id.get("type")
    return _section(name, version, license_id,
                    f"https://www.npmjs.com/package/{name}/v/{quote(version)}", package, docs)


def write_notices(stage: Path, root: Path) -> None:
    """Записать поставляемые уведомления для готовой папки приложения."""
    runtime = stage / "runtime"
    modules = stage / "node_modules"
    ui = root / "frontend" / "node_modules"
    sections = [
        "Сверка   /   Сторонние компоненты\n\n"
        "Лицензия Python — runtime/LICENSE.txt\n"
        "Лицензия Node.js — runtime/NODE-LICENSE.txt\n"
        "Условия для весов моделей приведены на страницах соответствующих моделей.",
        "1. Сервер и обработка документов",
        *_python(runtime / ("Lib/site-packages" if (runtime / "Lib/site-packages").exists()
                            else "lib/python3.14/site-packages")),
        "2. Интерфейс",
        *(_npm(ui / name, ui / name) for name in UI),
        "3. Локальный движок моделей",
        *(_npm(p, root / "node_modules" / p.relative_to(modules)) for p in _modules(modules)),
    ]
    if (stage / "review/tessdata/LICENSE").exists():
        sections.append("Tesseract tessdata_fast · rus + eng · Apache License 2.0\n"
                        "https://github.com/tesseract-ocr/tessdata_fast\n"
                        "Сведения о наборах и лицензия — review/tessdata/README.md и review/tessdata/LICENSE.")
    if (stage / "fonts/LICENSE_DEJAVU").exists():
        sections.append("Шрифты DejaVu Sans — fonts/LICENSE_DEJAVU")
    for path in sorted((modules / "@node-llama-cpp").glob("*/bins/*/_nlcBuildMetadata.json")):
        cpp = json.loads(path.read_bytes())["buildOptions"]["llamaCpp"]
        sections.append(f"{BAR}\nllama.cpp   {cpp['release']}\n"
                        f"https://github.com/{cpp['repo']}/tree/{cpp['release']}")
    (stage / "THIRD-PARTY-NOTICES.txt").write_text(
        "\n\n".join(sections) + "\n", encoding="utf-8", newline="\n"
    )
