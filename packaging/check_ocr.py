"""Проверка языков OCR в установленной копии на вымышленном PNG."""
from io import BytesIO
import platform
import sys


def check():
    if sys.platform == "darwin" and int(platform.release().split(".")[0]) < 24:
        print("Для OCR требуется macOS 15 или новее.", flush=True)
        return
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.pdfbase import pdfmetrics
    from review import documents, isolated_import

    documents._register_fonts()
    path = pdfmetrics.getFont("Sverka").face.filename
    font = ImageFont.truetype(path, 64)
    stream = BytesIO()
    with Image.new("RGB", (1320, 400), "white") as image:
        ImageDraw.Draw(image).text((40, 80), "Договор о сотрудничестве\nСрок приёмки 15 дней", font=font, fill="black")
        image.save(stream, "PNG")
    text, pages = isolated_import.read_with_info("образец.png", stream.getvalue())
    if pages != [1] or "Договор" not in text or "15 дней" not in text:
        raise RuntimeError("При проверке сборки не удалось распознать вымышленный скан.")
    print("Языки OCR доступны. Текст и срок в образце распознаны.", flush=True)
