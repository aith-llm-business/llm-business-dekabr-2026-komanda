"""Распознавание изображений офлайн в изолированном процессе импорта."""
from contextlib import ExitStack
from io import BytesIO
from math import isfinite
import os
from pathlib import Path

from .documents import _InputError

MAX_IMAGE_PIXELS = 32_000_000
MAX_EDGE = 2850
DATA = Path(__file__).with_name("tessdata")


def has_scan(page, body, contents):
    """Отличаем растровую страницу с номером или шапкой от текста с логотипом."""
    if len(body) >= 100:
        return False
    resources = page.get("/Resources")
    objects = resources.get_object().get("/XObject") if resources else None
    if objects:
        for ref in objects.get_object().values():
            item = ref.get_object()
            if item.get("/Subtype") == "/Image":
                if not body or int(item.get("/Width", 0)) * int(item.get("/Height", 0)) >= 400_000:
                    return True
            elif not body and item.get("/Subtype") == "/Form":
                return True
    # Для inline-изображений PDF отдельный XObject не нужен.
    return not body and contents is not None and b"BI" in contents.get_data()


class Scanner(ExitStack):
    """Один экземпляр OCR на документ. Картинку каждой страницы освобождаем сразу."""

    def __init__(self):
        super().__init__()
        self.api = None
        self.pdf = None

    def _recognize(self, image, index):
        if self.api is None:
            # Ни скачивания языков, ни вызова системного Tesseract. Один поток
            # не требует создания дочерних процессов при ограничениях POSIX.
            os.environ["OMP_THREAD_LIMIT"] = "1"
            try:
                from tesserocr import PyTessBaseAPI
                folder = "tessdata" if Path.cwd() == DATA.parent and DATA.name == "tessdata" else str(DATA)
                self.api = self.enter_context(PyTessBaseAPI(path=folder, lang="rus+eng"))
            except (ImportError, OSError, RuntimeError) as error:
                raise _InputError("Локальное распознавание сканов недоступно. "
                                  "Загрузите документ с текстом или вставьте текст вручную.") from error
        gray = image.convert("L")
        try:
            self.api.SetImageBytes(gray.tobytes(), gray.width, gray.height, 1, gray.width)
            self.api.SetSourceResolution(250)
            text = self.api.GetUTF8Text().strip()
        finally:
            self.api.Clear()
            gray.close()
        if not any(c.isalpha() for c in text):
            raise _InputError(f"Страница {index}. Не удалось распознать текст. "
                              "Проверьте качество скана или вставьте текст вручную.")
        return text

    def open_pdf(self, raw, count):
        import pypdfium2 as pdf
        self.pdf = self.enter_context(pdf.PdfDocument(raw))
        if len(self.pdf) != count:
            raise _InputError("Не удалось определить страницы PDF. Пересохраните документ.")

    def page(self, index):
        page = self.pdf[index - 1]
        try:
            width, height = page.get_size()
            if not all(isfinite(d) and 1 <= d <= 14400 for d in (width, height)):
                raise _InputError("Неподдерживаемые размеры страницы PDF.")
            bitmap = page.render(scale=min(MAX_EDGE / max(width, height), 4),
                                 grayscale=True, draw_annots=False)
            try:
                with bitmap.to_pil() as image:
                    return self._recognize(image, index)
            finally:
                bitmap.close()
        finally:
            page.close()

    def image(self, raw, extension):
        from PIL import Image, ImageOps

        fmt = "PNG" if extension == ".png" else "JPEG"
        with Image.open(BytesIO(raw), formats=[fmt]) as original:
            if original.width * original.height > MAX_IMAGE_PIXELS or max(original.size) > 16000:
                raise _InputError("Слишком большое изображение. Уменьшите его до 32 мегапикселей.")
            if getattr(original, "n_frames", 1) != 1:
                raise _InputError("Для проверки нужна одна страница. Разделите изображение на файлы.")
            original.thumbnail((MAX_EDGE, MAX_EDGE))
            with ImageOps.exif_transpose(original) as image:
                if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                    with image.convert("RGBA") as rgba, Image.new("RGB", image.size, "white") as white:
                        white.paste(rgba, mask=rgba.getchannel("A"))
                        return self._recognize(white, 1)
                return self._recognize(image, 1)
