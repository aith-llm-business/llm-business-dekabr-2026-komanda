"""Проверка изоляции на синтетическом примере до создания образа и после распаковки."""
import json
from pathlib import Path
import subprocess
import sys
import sysconfig
from time import monotonic


def check(app):
    sys.path.insert(0, str(app))
    from review import isolated_import
    from review.documents import extract_text

    root = Path(__file__).resolve().parents[2]
    case = next((root / "Тестовые документы").glob("01. */M01"))
    runner = Path(isolated_import.__file__).resolve()
    assert runner.is_relative_to(app)
    for fmt in ("docx", "pdf"):
        path = case / ("01 Договор." + fmt)
        sample = path.read_bytes()
        expected = extract_text(path.name, sample)
        payload = json.dumps(path.name).encode("ascii") + b"\n" + sample
        # До пользовательского слоя смотрим код возврата и stderr только
        # одноразового рабочего процесса на известном учебном входе.
        command = [sys.executable, "-I", "-S", "-B", "-X", "utf8", runner,
                   sysconfig.get_path("purelib")]
        direct = subprocess.run(command, input=payload, stdout=subprocess.PIPE,
                                env={}, close_fds=True, start_new_session=True, timeout=25)
        print("Импорт", fmt, "код", direct.returncode, "байты", len(direct.stdout), flush=True)
        direct.check_returncode()
        assert direct.stdout == ("+" + expected).encode()
        start = monotonic()
        measured = isolated_import._run_posix(payload)
        assert direct.stdout == measured
        print(f"Изолированный импорт {fmt} за {monotonic() - start:.2f} с", flush=True)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(strict=True))
