"""Синтетические сканы без сохранения документов или сетевых запросов."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

from review import documents, isolated_import, ocr


def fixture_image():
    image = Image.new("RGB", (1320, 400), "white")
    documents._register_fonts()
    path = pdfmetrics.getFont("Sverka").face.filename
    font = ImageFont.truetype(path, 64)
    ImageDraw.Draw(image).text((40, 80), "Договор о сотрудничестве\nСрок приёмки 15 дней", font=font, fill="black")
    return image


def scan(fmt):
    stream = BytesIO()
    with fixture_image() as image:
        image.save(stream, fmt)
    return stream.getvalue()


def mixed_scan():
    stream = BytesIO()
    doc = Canvas(stream, pagesize=(660, 200))
    doc.drawString(40, 100, "Before")
    doc.showPage()
    doc.drawImage(ImageReader(BytesIO(scan("PNG"))), 0, 0, 660, 200)
    doc.drawString(600, 20, "2")
    doc.showPage()
    doc.drawString(40, 100, "After")
    doc.showPage()
    doc.save()
    return stream.getvalue()


def require_ocr():
    if sys.platform == "darwin" and int(__import__("platform").release().split(".")[0]) < 24:
        pytest.skip("Распознавание требует macOS 15 или новее.")


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "PDF"])
def test_russian_scan_is_read_locally_in_subprocess(fmt):
    require_ocr()
    text, pages = isolated_import.read_with_info("образец." + fmt, scan(fmt))
    assert pages == [1]
    assert "Договор" in text and "15 дней" in text


def test_mix_of_pages_order_and_preview():
    require_ocr()
    raw = mixed_scan()
    text, pages = isolated_import.read_with_info("смешанный.pdf", raw)
    assert pages == [2]
    assert text.index("Before") < text.index("Договор") < text.index("After")
    args = {"digest": sha256(text.encode()).hexdigest(), "quotes": [], "page": 2}
    assert isolated_import._run(json.dumps(args).encode() + b"\n" + raw).startswith(b"3\n\x89PNG")


def test_no_misleading_success_if_ocr_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "DATA", tmp_path)
    with pytest.raises(ValueError, match="недоступно"):
        documents.extract_text("скан.pdf", mixed_scan())


def test_no_silent_skip_of_unreadable_scan():
    require_ocr()
    buffer = BytesIO()
    Image.new("RGB", (200, 300), "white").save(buffer, "PNG")
    with pytest.raises(ValueError, match="Страница 1"):
        isolated_import.read_with_info("скан.png", buffer.getvalue())


def test_limits_for_images_and_invalid_extensions(monkeypatch):
    raw = scan("PNG")
    monkeypatch.setattr(ocr, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ValueError, match="изображение"):
        documents.extract_text("большой.png", raw)
    with pytest.raises(ValueError, match="формат"):
        documents.extract_text("неверный.jpg", raw)


def test_page_limit_inclusive():
    stream = BytesIO()
    doc = Canvas(stream)
    for i in range(300):
        doc.drawString(40, 100, f"Clause {i+1}")
        doc.showPage()
    doc.save()
    raw = stream.getvalue()
    text, pages = isolated_import.read_with_info("договор.pdf", raw)
    assert text.endswith("Clause 300") and not pages
    document = PdfWriter(clone_from=BytesIO(raw))
    document.add_blank_page(150, 100)
    oversized = BytesIO()
    document.write(oversized)
    with pytest.raises(ValueError, match="300 страниц"):
        isolated_import.read_with_info("договор.pdf", oversized.getvalue())


def test_actual_bounds_and_metadata(monkeypatch):
    assert documents.MAX_BYTES == 50 * 1024**2
    assert documents.MAX_CHARS == 500_000
    text = "А" * documents.MAX_CHARS
    assert isolated_import.read_with_info("текст.txt", text.encode()) == (text, [])
    with pytest.raises(ValueError, match="500 000"):
        isolated_import.read_with_info("текст.txt", (text + "А").encode())
    for bad in (b"@[0]\nbody", b"@[301]\nbody", b"@[1,1]\nbody", b"@[true]\nbody", b"@notjson"):
        monkeypatch.setattr(isolated_import, "_run", lambda payload: bad)
        with pytest.raises(ValueError, match="безопасно"):
            isolated_import.read_with_info("договор.pdf", b"test")


def test_model_files_match_release():
    for lang, checksum in (
        ("eng", "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
        ("rus", "e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225"),
    ):
        assert sha256((Path(ocr.DATA) / (lang + ".traineddata")).read_bytes()).hexdigest() == checksum
