"""Импорт вымышленных документов в отдельном процессе Windows."""
from io import BytesIO
import os
import sys
import time

from docx import Document
import pytest
from reportlab.pdfgen.canvas import Canvas

from review import documents, isolated_import as worker

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Проверка Windows Job Object")


def make_pdf():
    stream = BytesIO()
    canvas = Canvas(stream)
    canvas.drawString(40, 100, "Sample contract")
    canvas.showPage()
    canvas.save()
    return stream.getvalue()


def make_word():
    stream = BytesIO()
    document = Document()
    document.add_paragraph("Проверка договора")
    document.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize("filename,content,expected", [
    ("пример.PDF", make_pdf, "Sample contract"),
    ("проверка.docx", make_word, "Проверка договора"),
])
def test_loads_document_with_limits_before_sending_input(monkeypatch, filename, content, expected):
    import win32job

    raw = content()
    checked = []
    limit, start = worker._limit, worker.subprocess.Popen

    def observe(job, pid):
        limit(job, pid)
        assert pid != os.getpid()
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        flags = info["BasicLimitInformation"]["LimitFlags"]
        assert flags & win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        assert flags & win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        assert flags & win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        assert info["BasicLimitInformation"]["ActiveProcessLimit"] == 1
        assert info["ProcessMemoryLimit"] == worker.MEMORY_BYTES
        checked.append(pid)

    def launch(args, **options):
        assert filename not in " ".join(args)
        assert options["close_fds"]
        assert set(options["env"]) == {"SystemRoot"}
        assert options["stderr"] == worker.subprocess.DEVNULL
        return start(args, **options)

    monkeypatch.setattr(worker, "_limit", observe)
    monkeypatch.setattr(worker.subprocess, "Popen", launch)
    monkeypatch.setattr(documents, "extract_text", lambda *args: pytest.fail("Разбор внутри сервера"))
    assert worker.read_document(filename, raw) == expected
    assert len(checked) == 1


@pytest.mark.parametrize("filename", ["архив.docx", "документ.pdf"])
def test_worker_preserves_public_errors(filename):
    with pytest.raises(ValueError) as direct:
        documents.extract_text(filename, b"example")
    with pytest.raises(ValueError) as isolated:
        worker.read_document(filename, b"example")
    assert str(isolated.value) == str(direct.value)


def test_no_fallback_if_limits_unavailable(monkeypatch):
    def unavailable(*args):
        raise OSError("Внутренние сведения")

    monkeypatch.setattr(worker, "_limit", unavailable)
    with pytest.raises(ValueError) as error:
        worker.read_document("пример.pdf", make_pdf())
    assert str(error.value) == worker.FAILED


def test_timeout_stops_process_and_next_import_succeeds(monkeypatch):
    raw = make_pdf()
    with monkeypatch.context() as settings:
        settings.setattr(worker, "TIMEOUT", .015)
        start = time.monotonic()
        with pytest.raises(ValueError):
            worker.read_document("пример.pdf", raw)
        assert time.monotonic() - start < 5
    assert worker.read_document("пример.pdf", raw) == "Sample contract"


def test_plain_text_and_early_size_limit(monkeypatch):
    monkeypatch.setattr(worker, "_run", lambda *args: pytest.fail("Лишний процесс"))
    assert worker.read_document("номер.txt", "Договор".encode()) == "Договор"
    with pytest.raises(ValueError, match="50 МБ"):
        worker.read_document("номер.pdf", bytes(documents.MAX_BYTES + 1))
