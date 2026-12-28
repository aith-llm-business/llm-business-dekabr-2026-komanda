"""Ограничение памяти и времени разбора PDF и DOCX в отдельном процессе Windows."""

import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
from threading import Timer

MEMORY_BYTES = 256 * 1024 * 1024
TIMEOUT = 12.0
FAILED = "Не удалось безопасно прочитать документ. Пересохраните его или вставьте текст."
EXPIRED = "Чтение файла заняло слишком много времени. Сократите документ или вставьте текст."


def _worker():
    # Интерпретатор запущен с -I -S. До назначения лимитов родитель ничего не передаёт.
    filename = json.loads(sys.stdin.buffer.readline(16384))
    sys.path.extend((sys.argv[1], str(Path(__file__).resolve().parents[1])))
    from review.documents import MAX_BYTES, extract_text

    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    if isinstance(filename, dict):
        from hashlib import sha256
        from review.preview import render
        text = extract_text("document.pdf", raw).strip()
        if sha256(text.encode()).hexdigest() != filename["digest"]:
            sys.stdout.buffer.write(b"mismatch")
        else:
            sys.stdout.buffer.write(render(filename, raw))
        return
    try:
        result = "+" + extract_text(filename, raw)
    except ValueError as error:
        result = "-" + str(error)
    sys.stdout.buffer.write(result.encode("utf-8"))


def _limit(job, pid):
    import win32api
    import win32con
    import win32job

    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] = (
        win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY | win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        | win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    info["BasicLimitInformation"]["ActiveProcessLimit"] = 1
    info["ProcessMemoryLimit"] = MEMORY_BYTES
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
    try:
        win32job.AssignProcessToJobObject(job, handle)
    finally:
        handle.Close()


def _run(payload):
    import win32job

    # Стартовый exe виртуальной среды Windows сам создаёт дочерний процесс.
    # Запускаем базовый Python напрямую, чтобы ограничить именно обработчик.
    command = [sys._base_executable, "-I", "-S", "-B", str(Path(__file__).resolve()),
               sysconfig.get_path("purelib")]
    job = win32job.CreateJobObject(None, "")
    try:
        with subprocess.Popen(command, env={"SystemRoot": os.environ["SystemRoot"]},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                              close_fds=True) as process:
            # В Windows запись в stdin может блокироваться до начала отсчёта
            # тайм-аута communicate. Таймер прерывает и эту часть обмена.
            expired = False

            def expire():
                nonlocal expired
                expired = True
                process.kill()

            timer = Timer(TIMEOUT, expire)
            try:
                timer.start()
                _limit(job, process.pid)
                output, _ = process.communicate(payload, timeout=TIMEOUT)
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()
                if timer.ident is not None:
                    timer.join()
            if expired:
                raise subprocess.TimeoutExpired(command, TIMEOUT)
            if process.returncode:
                raise RuntimeError
            return output
    finally:
        job.Close()


def read_document(filename: str, raw: bytes) -> str:
    from .documents import MAX_BYTES, MAX_CHARS, extract_text

    # Проверки имени, длины и TXT не запускают разбор сложных контейнеров.
    if (not raw or len(raw) > MAX_BYTES or not filename or len(filename) > 255
            or Path(filename).suffix.lower() not in {".docx", ".pdf"}):
        return extract_text(filename, raw)
    try:
        data = _run(json.dumps(filename).encode("ascii") + b"\n" + raw)
        output = data[1:].decode("utf-8")
    except subprocess.TimeoutExpired:
        raise ValueError(EXPIRED) from None
    except Exception:
        # При недоступных ограничениях не запускаем парсер внутри процесса сервера.
        raise ValueError(FAILED) from None
    if data.startswith(b"-") and 0 < len(output) <= 512:
        raise ValueError(output)
    if not data.startswith(b"+") or not 0 < len(output) <= MAX_CHARS:
        raise ValueError(FAILED)
    return output


if __name__ == "__main__":
    _worker()
