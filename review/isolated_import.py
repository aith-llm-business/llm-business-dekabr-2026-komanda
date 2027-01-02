"""Ограничение памяти и времени разбора файлов и распознавания сканов в отдельном процессе."""

import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
from threading import Timer

MEMORY_BYTES = 512 * 1024 * 1024
TIMEOUT = 120.0
FAILED = "Не удалось безопасно прочитать документ. Пересохраните его или вставьте текст."
EXPIRED = "Чтение файла заняло слишком много времени. Сократите документ или вставьте текст."


def _limit_posix():
    import resource

    def cap(kind, value):
        soft, hard = resource.getrlimit(kind)
        limit = min(n for n in (soft, hard, value) if n != resource.RLIM_INFINITY)
        resource.setrlimit(kind, (limit, limit))

    cap(resource.RLIMIT_CORE, 0)
    cap(resource.RLIMIT_FSIZE, 0)
    cap(resource.RLIMIT_NPROC, 0)
    cap(resource.RLIMIT_CPU, int(TIMEOUT))
    if sys.platform == "darwin":
        # Mach VM учитывает уже зарезервированные области Python и библиотек.
        # Задаём предел прироста, а родитель до передачи файла и во время
        # разбора отдельно ограничивает общий RSS теми же 512 МиБ.
        import psutil
        baseline = psutil.Process().memory_info()
        if baseline.rss > MEMORY_BYTES:
            raise MemoryError
        cap(resource.RLIMIT_DATA, baseline.vms + MEMORY_BYTES)
    else:
        cap(resource.RLIMIT_AS, MEMORY_BYTES)


def _worker():
    # В Windows ограничения назначает родитель до записи. В Unix устанавливаем
    # лимиты в новом интерпретаторе до чтения данных, без preexec_fn в сервере.
    if os.name == "posix":
        sys.path.append(sys.argv[1])
        _limit_posix()
    filename = json.loads(sys.stdin.buffer.readline(16384))
    if os.name != "posix":
        sys.path.append(sys.argv[1])
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    # Внутренний загрузчик языков Tesseract в Windows не понимает
    # некоторые пути с кириллицей. Меняем каталог только у импортёра.
    if os.name == "nt":
        os.chdir(Path(__file__).resolve().parent)
    from review.documents import MAX_BYTES, extract_text, extract_with_info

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
        text, pages = extract_with_info(filename, raw)
        header = "@" + json.dumps(pages) + "\n" if pages else "+"
        result = header + text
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


def _run_posix(payload):
    import selectors
    import signal
    from time import monotonic

    command = [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(Path(__file__).resolve()),
               sysconfig.get_path("purelib")]
    end = monotonic() + TIMEOUT
    with subprocess.Popen(command, env={}, close_fds=True, start_new_session=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, bufsize=0) as process:
        try:
            watch = None
            if sys.platform == "darwin":
                try:
                    import psutil
                except ImportError:
                    raise RuntimeError from None
                try:
                    watch = psutil.Process(process.pid)
                except psutil.Error:
                    raise RuntimeError from None
            data, output = memoryview(payload), bytearray()
            with selectors.DefaultSelector() as selector:
                # Срок действует и на запись входного файла, и на чтение ответа.
                for stream, event in ((process.stdin, selectors.EVENT_WRITE),
                                      (process.stdout, selectors.EVENT_READ)):
                    os.set_blocking(stream.fileno(), False)
                    selector.register(stream, event)
                while selector.get_map() or process.poll() is None:
                    left = end - monotonic()
                    if left <= 0:
                        raise subprocess.TimeoutExpired(command, TIMEOUT)
                    if watch is not None and process.poll() is None:
                        try:
                            if watch.memory_info().rss > MEMORY_BYTES:
                                raise RuntimeError
                        except psutil.Error:
                            # В macOS процесс может исчезнуть из таблицы Mach
                            # до того, как waitpid заметит его завершение.
                            # Без наблюдения разрешаем только подтверждённый выход.
                            try:
                                process.wait(timeout=min(0.1, left))
                            except subprocess.TimeoutExpired:
                                raise RuntimeError("RSS недоступен") from None
                            watch = None
                    for key, event in selector.select(min(0.05, left)):
                        if event == selectors.EVENT_WRITE:
                            try:
                                data = data[os.write(key.fd, data[:65536]):]
                            except BlockingIOError:
                                continue
                            if not data:
                                selector.unregister(key.fileobj)
                                process.stdin.close()
                        else:
                            try:
                                chunk = os.read(key.fd, 65536)
                            except BlockingIOError:
                                continue
                            if not chunk:
                                selector.unregister(key.fileobj)
                            output.extend(chunk)
                            if len(output) > 9_000_128:  # PNG и номер страницы
                                raise RuntimeError
            if process.returncode:
                raise RuntimeError(f"Код завершения импортёра {process.returncode}")
            return bytes(output)
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def _run(payload):
    if sys.platform in {"linux", "darwin"}:
        return _run_posix(payload)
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
    return read_with_info(filename, raw)[0]


def read_with_info(filename: str, raw: bytes) -> tuple[str, list[int]]:
    from .documents import MAX_BYTES, MAX_CHARS, MAX_PDF_PAGES, extract_with_info

    # Текстовые файлы и недопустимые входы не требуют запуска парсеров.
    if (not raw or len(raw) > MAX_BYTES or not filename or len(filename) > 255
            or Path(filename).suffix.lower() not in {".docx", ".pdf", ".png", ".jpg", ".jpeg"}):
        return extract_with_info(filename, raw)
    try:
        data = _run(json.dumps(filename).encode("ascii") + b"\n" + raw)
        output = data[1:].decode("utf-8")
        pages = []
        if data.startswith(b"@"):
            header, output = output.split("\n", 1)
            if len(header) > 2048:
                raise ValueError
            pages = json.loads(header)
            if (not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PDF_PAGES
                    or any(type(n) is not int or not 1 <= n <= MAX_PDF_PAGES for n in pages)
                    or pages != sorted(set(pages))):
                raise ValueError
    except subprocess.TimeoutExpired:
        raise ValueError(EXPIRED) from None
    except Exception:
        # При недоступных ограничениях не запускаем парсер внутри процесса сервера.
        raise ValueError(FAILED) from None
    if data.startswith(b"-") and 0 < len(output) <= 512:
        raise ValueError(output)
    if not data.startswith((b"+", b"@")) or not 0 < len(output) <= MAX_CHARS:
        raise ValueError(FAILED)
    return output, pages


if __name__ == "__main__":
    _worker()
