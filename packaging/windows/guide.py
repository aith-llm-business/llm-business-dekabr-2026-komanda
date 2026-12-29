"""Двухстраничная памятка из корня проекта: python -B packaging/windows/guide.py ПАПКА_РЕЛИЗА."""

import argparse
from pathlib import Path
import sys

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from review.documents import _register_fonts

INK = "#162849"
SLATE = "#455D7C"
BLUE = "#2454CA"
ICE = "#EFF5FF"
LINE = "#DCE6F4"
W, H = A4
LEFT, RIGHT = 41, W - 41
PAGE = "https://github.com/aith-llm-business/llm-business-dekabr-2026-komanda/releases"


class Guide:
    headers = ("WINDOWS x64", "WINDOWS x64")

    def __init__(self, path):
        _register_fonts()
        self.c = Canvas(str(path), pagesize=A4, pageCompression=True)
        self.c.setTitle("Сверка • Установка и первая проверка")
        self.c.setAuthor("Команда «Сверки»")
        self.c.setSubject("Инструкция для Windows x64 и ручная проверка комплекта M06")

    def label(self, x, y, value, size=11.2, color=INK, bold=False, right=False, end=RIGHT):
        font = "Sverka-Bold" if bold else "Sverka"
        width = stringWidth(value, font, size)
        if right:
            x -= width
        if x + width > end + .02 or x < 0:
            raise ValueError(f"{x+width-end:.1f} пт за полем: {value}")
        self.c.setFont(font, size)
        self.c.setFillColor(HexColor(color))
        self.c.drawString(x, H - y, value)
        return width

    def block(self, x, y, *lines, size=11.2, leading=16.5, color=INK):
        for i, line in enumerate(lines):
            self.label(x, y + leading * i, line, size, color)

    def box(self, x, y, w, h, color=ICE, r=10):
        self.c.setFillColor(HexColor(color))
        self.c.roundRect(x, H - y - h, w, h, r, stroke=0, fill=1)

    def line(self, x1, y1, x2, y2, color=LINE, weight=.8):
        self.c.setStrokeColor(HexColor(color))
        self.c.setLineWidth(weight)
        self.c.setLineCap(1)
        self.c.line(x1, H - y1, x2, H - y2)

    def step(self, n, y, title):
        self.box(LEFT, y - 15, 22, 22, BLUE, 7)
        self.label(LEFT + 7.7, y, str(n), 11.3, "#FFFFFF", True)
        self.label(74, y + .5, title, 14.2, bold=True)

    def header(self, page, title, lead):
        self.c.bookmarkPage(str(page))
        self.c.addOutlineEntry(title, str(page))
        self.box(41, 36, 18, 21, "#92BEFF", 5)
        self.box(46, 32, 19, 22, BLUE, 5)
        self.line(50.5, 37.5, 60.5, 37.5, "#FFFFFF", 1.65)
        self.line(50.5, 41, 55, 41, "#FFFFFF", 1.65)
        self.line(52.5, 46, 55, 48.5, "#FFFFFF", 1.65)
        self.line(55, 48.5, 60.5, 43, "#FFFFFF", 1.65)
        self.label(74, 51, "Сверка", 18, INK, True)
        self.label(RIGHT, 49, "РУКОВОДСТВО   /   " + self.headers[page-1], 9.5, SLATE, True, True)
        self.line(LEFT, 72, RIGHT, 72)
        self.label(LEFT, 113, title, 26, INK, True)
        self.label(LEFT, 137, lead, 11.9, SLATE)
        self.line(LEFT, 786, RIGHT, 786)
        link = self.label(LEFT, 807, "Открыть выпуски «Сверки» на GitHub", 10, BLUE, True)
        self.c.linkURL(PAGE, (LEFT, H - 811, LEFT + link, H - 796), relative=0, thickness=0)
        self.label(RIGHT, 807, f"0{page}   /   0{len(self.headers)}", 10, SLATE, True, True)

    def setup(self):
        self.header(1, "Установка на Windows",
                    "У каждого участника своя локальная копия. Python и Node.js уже в комплекте.")
        self.step(1, 180, "Скачайте файлы одного выпуска")
        self.block(74, 204,
                   "Откройте ссылку внизу страницы. Скачайте Sverka-Setup.exe, SHA256SUMS.txt",
                   "и архив Sverka-Test-Documents.zip. Распакуйте архив в отдельную папку.")
        self.box(74, 238, RIGHT - 74, 84)
        self.block(87, 257,
                   "Установщик без цифровой подписи. Откройте PowerShell в папке загрузки.",
                   "Выполните команду и сравните хеш со строкой EXE в SHA256SUMS.txt.",
                   size=10.6, leading=15.3)
        self.label(87, 291, "Get-FileHash .\\Sverka-Setup.exe -Algorithm SHA256", 10.8, BLUE, True)
        self.label(87, 309, "При несовпадении или блокировке Windows остановите установку.", 10.4, SLATE)
        self.step(2, 356, "Запустите Sverka-Setup.exe и выберите режим")
        self.box(74, 375, RIGHT - 74, 111, "#F5F8FD")
        for i, (name, data, note) in enumerate((
            ("Без модели", "Без загрузки", "Для первого теста по правилам"),
            ("Qwen3 1.7B", "1,11 ГБ", "Правила и небольшая модель"),
            ("Qwen3.5 4B", "2,74 ГБ", "Правила и более крупная модель"),
        )):
            y = 398 + 37 * i
            if i:
                self.line(87, y - 23, RIGHT - 13, y - 23)
            self.label(87, y, name, 11.2, BLUE if not i else INK, True, end=205)
            self.label(211, y, data, 10.9, SLATE, end=316)
            self.label(322, y, note, 10.9, end=RIGHT - 9)
        self.block(74, 507,
                   "Для загрузки модели с Hugging Face нужен интернет. После установки проверка",
                   "работает на компьютере. Содержимое договоров остаётся на нём.")
        self.step(3, 560, "Установите «Сверку» для своей учётной записи Windows")
        self.block(74, 584,
                   "Выберите папку Sverka на локальном диске NTFS. Оставьте флажок создания",
                   "ярлыка и нажмите «Установить». В конце оставьте «Запустить Сверку».",
                   "В браузере нажмите «Зарегистрироваться». Придумайте вымышленные имя",
                   "и адрес почты, задайте отдельный пароль и нажмите «Создать аккаунт».")
        self.box(LEFT, 658, RIGHT - LEFT, 105, "#EAF6F5")
        self.label(56, 682, "Как открыть и закрыть приложение", 12.5, "#12655B", True)
        self.block(56, 703,
                   "Запустите «Сверку» с ярлыка. Адрес для входа в браузере — http://127.0.0.1:18741/",
                   "Закрытие вкладки оставляет сервер запущенным. Чтобы его остановить, нажмите",
                   "правой кнопкой на значок «Сверки» рядом с часами и выберите «Завершить работу».",
                   size=10.9)
        self.c.showPage()

    def test(self):
        self.header(len(self.headers), "Первая проверка договора",
                    "M06  /  Съёмка образцов керамики. Для теста используйте только вымышленные данные.")
        self.step(1, 179, "Откройте комплект M06")
        self.block(74, 203,
                   "В архиве найдите «Тестовые документы» → «02. Явные нарушения» → M06.",
                   "В «Сверке» нажмите «Новая проверка» и укажите в названии код M06.")
        self.step(2, 257, "Загрузите три документа и заполните сделку")
        self.block(74, 281,
                   "На каждом шаге нажмите «Загрузить файл», проверьте текст и выберите «Далее».",
                   "В поле «Договор» загрузите 01 Договор.docx, в «Шаблон» — 02 Шаблон.docx,",
                   "в «Регламент» — 03 Регламент.docx. На шаге «Сделка» введите три числа",
                   "из файла 04 Сделка.txt без пробелов и единиц измерения.")
        self.box(74, 347, RIGHT - 74, 62)
        for i, (field, value) in enumerate((
            ("Стоимость, руб.", "92000"), ("Оплата, кал. дней", "14"), ("Приёмка, кал. дней", "5"),
        )):
            x = 89 + i * 160
            if i:
                self.line(x - 15, 360, x - 15, 396, "#C6D9F9")
            self.label(x, 368, field, 10.4, SLATE, end=x + 144)
            self.label(x, 394, value, 18, BLUE, True)
        self.step(3, 448, "Проверьте замечания и сохраните решение")
        self.block(74, 472,
                   "Если доступен выбор режима, укажите «Только правила». Нажмите кнопку",
                   "«Проверить договор». Сверьте цитаты и основания. Нажмите «Принять» для",
                   "обоснованного замечания или «Отклонить» и объясните причину.",
                   "Выберите решение и нажмите «Применить решение». Исходный файл сохранится",
                   "без изменений. Выгрузите отчёт в PDF. Откройте проверку из «Истории».")
        self.step(4, 578, "Сопоставьте результат с эталоном")
        self.block(74, 602,
                   "Запишите в Журнал.csv формат, фактический режим, время, замечания и решение.",
                   "Затем откройте «Эталонные ответы» → M06.pdf. Отметьте пропуски и лишние",
                   "сигналы. Повторите тест с PDF или с ИИ, меняя по одному условию за раз.")
        self.box(LEFT, 670, RIGHT - LEFT, 93, "#F5F8FD")
        self.label(56, 694, "Что останется на компьютере", 12.5, INK, True)
        self.block(56, 714,
                   "После удаления приложения папки instance с данными и models с моделями остаются.",
                   "Ключ связан с системным профилем. Перед сменой компьютера создайте переносимую",
                   "резервную копию с паролем и проверьте её восстановление.",
                   size=10.8)
        self.c.showPage()

    def save(self):
        self.setup()
        self.test()
        self.c.save()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    destination = cli.parse_args().out / "Sverka-User-Guide.pdf"
    Guide(destination).save()
    print(destination)
