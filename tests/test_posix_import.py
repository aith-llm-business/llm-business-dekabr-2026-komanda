"""Используем только синтетические документы и отдельный интерпретатор Python."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from docx import Document
import pytest
from reportlab.pdfgen.canvas import Canvas

from review import documents, isolated_import as worker

pytestmark = pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="Проверка POSIX")
SAMPLE = "Срок оплаты — пять дней"


def document(extension):
    buffer = BytesIO()
    if extension == "docx":
        doc = Document()
        doc.add_paragraph(SAMPLE)
        doc.save(buffer)
    else:
        documents._register_fonts()
        pdf = Canvas(buffer)
        pdf.setFont("Sverka", 12)
        pdf.drawString(40, 100, SAMPLE)
        pdf.showPage()
        pdf.save()
    return buffer.getvalue()


@pytest.mark.parametrize("ext", ["pdf", "docx"])
def test_isolated_cyrillic_document(monkeypatch, ext):
    filename = "Проверка договора." + ext
    raw = document(ext)
    start = subprocess.Popen

    def observe(command, **options):
        assert options["start_new_session"] and options["close_fds"]
        assert options["env"] == {} and options["stderr"] == subprocess.DEVNULL
        assert filename not in " ".join(command)
        return start(command, **options)

    monkeypatch.setattr(worker.subprocess, "Popen", observe)
    monkeypatch.setattr(documents, "extract_text", lambda *_: pytest.fail("Разбор в сервере"))
    assert worker.read_document(filename, raw) == SAMPLE
    if ext == "pdf":
        options = dict(page=1, digest=sha256(SAMPLE.encode()).hexdigest(), quotes=["оплаты"])
        preview = worker._run(json.dumps(options).encode() + b"\n" + raw)
        assert preview.startswith(b"1\n\x89PNG\r\n\x1a\n")
        options["digest"] = "0" * 64
        assert worker._run(json.dumps(options).encode() + b"\n" + raw) == b"mismatch"


def test_resource_limits_in_disposable_interpreter():
    command = """
import resource, sys, sysconfig
sys.path.insert(0,sys.argv[1])
sys.path.append(sysconfig.get_path("purelib"))
from review.isolated_import import _limit_posix, MEMORY_BYTES, TIMEOUT
_limit_posix()
if sys.platform == 'darwin':
    import psutil
    bounds = (resource.RLIMIT_DATA, psutil.Process().memory_info().vms + MEMORY_BYTES)
else:
    bounds = (resource.RLIMIT_AS, MEMORY_BYTES)
for kind, maximum in [bounds, (resource.RLIMIT_CPU, TIMEOUT),
                      (resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 0),
                      (resource.RLIMIT_NPROC, 0)]:
    soft, hard = resource.getrlimit(kind)
    assert 0 <= soft <= hard <= maximum
"""
    subprocess.run([sys.executable, "-I", "-S", "-B", "-c", command,
                    Path(__file__).resolve().parents[1]], check=True, timeout=10)


def test_timeout_and_recovery(monkeypatch):
    pdf = document("pdf")
    with monkeypatch.context() as settings:
        settings.setattr(worker, "TIMEOUT", 0)
        with pytest.raises(ValueError) as error:
            worker.read_document("Срок.pdf", pdf)
        assert str(error.value) == worker.EXPIRED
    assert worker.read_document("Срок.pdf", pdf) == SAMPLE


def test_mac_memory_monitor_fails_closed(monkeypatch):
    pdf = document("pdf")
    process = SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=worker.MEMORY_BYTES + 1))
    fake = SimpleNamespace(Process=lambda pid: process, NoSuchProcess=ProcessLookupError, Error=OSError)
    monkeypatch.setitem(sys.modules, "psutil", fake)
    monkeypatch.setattr(worker.sys, "platform", "darwin")
    with pytest.raises(ValueError) as error:
        worker.read_document("Срок.pdf", pdf)
    assert str(error.value) == worker.FAILED
