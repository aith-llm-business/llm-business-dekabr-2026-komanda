"""Постраничный просмотр без сохранения исходного PDF и без исполнения сценариев."""
from io import BytesIO
import json
from subprocess import TimeoutExpired
from math import isfinite

from . import documents
from .isolated_import import _run


def _excerpt(quote):
    # Заголовок процесса разбора ограничен 16 КиБ. Оставляем запас для
    # остальных полей даже при 20 цитатах с экранированными символами.
    # Извлечение даёт LF, PDFium — CRLF. При поиске пробел совпадает
    # также с переносом строки.
    text = " ".join(quote.split())
    if len(json.dumps(text, ensure_ascii=False).encode()) <= 720:
        return text
    prefix = text[:100]
    return prefix.rsplit(" ", 1)[0] if text[100:101] != " " else prefix


def render(options, raw):
    import pypdfium2 as pdf
    from PIL import ImageDraw

    with pdf.PdfDocument(raw) as document:
        number = options["page"]
        if not 1 <= number <= len(document):
            raise ValueError
        page = document[number-1]
        width, height = page.get_size()
        if not all(isfinite(d) and 1 <= d <= 14400 for d in (width, height)):
            raise ValueError
        scale = min(1550/max(width, height), 3)
        bitmap = page.render(scale=scale, draw_annots=False)
        image = bitmap.to_pil().convert("RGB")
        overlay = ImageDraw.Draw(image, "RGBA")
        text = page.get_textpage()
        for phrase in options["quotes"]:
            if not phrase:
                continue
            search = text.search(phrase, match_case=True)
            for _ in range(12):
                match = search.get_next()
                if not match:
                    break
                for i in range(text.count_rects(*match)):
                    left, bottom, right, top = text.get_rect(i)
                    a, b = bitmap.get_posconv(page).to_bitmap(left, top)
                    x, y = bitmap.get_posconv(page).to_bitmap(right, bottom)
                    overlay.rectangle((min(a,x),min(b,y),max(a,x),max(b,y)),fill=(255,183,25,90))
            search.close()
        buffer = BytesIO()
        image.save(buffer, "PNG")
        return str(len(document)).encode("ascii") + b"\n" + buffer.getvalue()


def install(app, find_report):
    from flask import abort, request, send_file

    @app.post("/api/reports/<report_id>/preview/<int:page>")
    def preview(report_id, page):
        report = find_report(report_id)
        file = request.files.get("file")
        if not file or not file.filename.lower().endswith(".pdf") or page < 1:
            abort(400, "Выберите исходный договор в формате PDF.")
        raw = file.read(documents.MAX_BYTES + 1)
        if not raw.startswith(b"%PDF") or len(raw)>documents.MAX_BYTES:
            abort(400, "Проверьте формат и размер файла.")
        from hashlib import sha256
        params = dict(page=page, digest=sha256(report["inputs"]["contract"].strip().encode()).hexdigest(),
                      quotes=[_excerpt(f["quote"]) for f in report["findings"] if f["quote"]][:20])
        try:
            result = _run(json.dumps(params,ensure_ascii=False).encode()+b"\n"+raw)
            if result == b"mismatch":
                abort(409, "Извлечённый текст отличается от проверенного договора. Выберите его исходный PDF.")
            count, data = result.split(b"\n",1)
            if not count.isdigit() or not data.startswith(b"\x89PNG") or len(data)>9_000_000:
                raise ValueError
        except (ValueError, RuntimeError, OSError, TimeoutError, TimeoutExpired):
            abort(400, "Не удалось показать страницу. Откройте текст договора.")
        find_report(report_id)
        response = send_file(BytesIO(data), mimetype="image/png")
        response.headers["X-Pages"] = str(int(count))
        return response
