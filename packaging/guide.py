"""Установка, обновление и первая проверка в настольной «Сверке»."""
import argparse
from pathlib import Path
from windows.guide import Guide, BLUE, LEFT, RIGHT, SLATE
from review.version import VERSION


class DesktopGuide(Guide):
    headers = (f"WINDOWS x64   •   {VERSION}", "macOS   /   LINUX",
               f"ОБНОВЛЕНИЕ   •   {VERSION}", "ПЕРВАЯ ПРОВЕРКА")

    def update(self):
        self.header(3, "Как обновить «Сверку»",
                    "Сохраните работу. Администратор создаёт копию в разделе «Хранение данных».")
        self.step(1, 176, "Скачайте подходящий файл")
        self.box(74, 193, RIGHT - 74, 82)
        self.label(87, 215, "Если у вас выпуск 1.0 или 1.1", 11.6, BLUE, True)
        self.block(87, 235,
                   "Встроенной проверки обновлений ещё нет. Откройте выпуски на GitHub по",
                   "ссылке внизу страницы. Выберите пакет и сверьте SHA-256 по стр. 1 или 2.",
                   size=10.6)
        self.label(74, 301, "Начиная с версии 1.2", 11.6, BLUE, True)
        self.block(74, 323,
                   "Через аватар откройте «Личный кабинет» → «Обновления». Нажмите",
                   "«Проверить обновления». Если есть новая версия, выберите «Скачать обновление».",
                   "Дождитесь подтверждения контрольной суммы и откройте загрузки браузера.",
                   "Установку вы запускаете вручную. При ошибке проверки не открывайте файл.", size=10.9)
        self.step(2, 411, "Остановите приложение и установите обновление")
        self.block(74, 436,
                   "Закрытия вкладки недостаточно. В Windows выберите «Завершить работу»",
                   "у значка рядом с часами. На Mac и Linux закройте окно запуска.", size=10.9)
        self.box(74, 470, RIGHT-74, 101, "#F5F8FD")
        for i, (device, action) in enumerate((
            ("Windows", "Откройте EXE, проверьте папку и нажмите «Обновить»."),
            ("macOS", "Откройте DMG и замените «Сверку» в «Программах»."),
            ("Linux", "Замените AppImage и разрешите запуск нового файла."),
        )):
            y = 492 + 33 * i
            if i:
                self.line(87, y - 21, RIGHT - 14, y - 21)
            self.label(87, y, device, 11, bold=True, end=166)
            self.label(167, y, action, 10.7)
        self.block(74, 594,
                   "Войдите под прежней учётной записью. Проверьте номер версии в разделе",
                   "«Обновления» и откройте сохранённую проверку из «Истории».", size=10.8)
        self.step(3, 648, "Попробуйте новые возможности")
        self.block(74, 674,
                   "В «Новой проверке» сверьте «Состав комплекта». Режим «Автоматически»",
                   "начинает с правил и при необходимости подключает локальную модель.",
                   "В «Библиотеке» откройте «Базу знаний», чтобы предложить исключение или",
                   "рекомендацию для контрагента. При отклонении замечания укажите причину.",
                   "В разделе «Аналитика» можно изучить сводку и разобрать спорные случаи.",
                   size=10.8, leading=18)
        self.c.showPage()

    def save(self):
        self.c.setTitle(f"Сверка {VERSION} • Установка, обновление и первая проверка")
        self.c.setSubject("Сверка для Windows, Linux и macOS. Пример проверки M06.")
        self.setup()
        self.header(2, "Установка на macOS и Linux",
                    "Скачайте свой пакет и Sverka-Test-Documents.zip. Распакуйте архив примеров.")
        self.step(1, 176, "Выберите файл для своего компьютера")
        self.box(74, 194, RIGHT-74, 101)
        for i, (device, package) in enumerate((
            ("Mac с чипом Apple", "Sverka-macOS-Apple-Silicon.dmg"),
            ("Mac с процессором Intel", "Sverka-macOS-Intel.dmg"),
            ("Linux x86_64", "Sverka-Linux-x64.AppImage"),
        )):
            y = 216 + 33*i
            if i:
                self.line(87, y-21, RIGHT-14, y-21)
            self.label(87, y, device, 11, bold=True, end=262)
            self.label(265, y, package, 11, BLUE)
        self.block(74, 318,
                   "Сравните SHA-256 файла с соответствующей строкой SHA256SUMS.txt.",
                   "В терминале macOS выполните shasum -a 256 с именем файла, в Linux — sha256sum.",
                   "Если сумма отличается, остановите установку.", size=10.6)
        self.step(2, 393, "Откройте приложение")
        self.label(74, 419, "macOS 14 или новее", 12, BLUE, True)
        self.block(74, 440,
                   "Тип процессора указан в меню Apple → «Об этом Mac». Откройте образ DMG,",
                   "перетащите «Сверку» в «Программы» и запустите оттуда. Нужна «Связка ключей».",
                   "Сборка без Developer ID и нотариализации Apple. Если система блокирует запуск,",
                   "не отключайте защиту. Сообщите команде текст предупреждения.", size=10.7)
        self.label(74, 520, "Linux", 12, BLUE, True)
        self.block(74, 541,
                   "В свойствах AppImage разрешите запуск как программы и откройте файл.",
                   "Нужны графический сеанс, D-Bus и разблокированное хранилище Secret Service.",
                   "Без FUSE запустите ./Sverka-Linux-x64.AppImage --appimage-extract-and-run",
                   "из папки с файлом. Устанавливать Python и Node.js отдельно не требуется.", size=10.7)
        self.step(3, 632, "Выберите режим и нажмите «Запустить»")
        self.block(74, 656,
                   "Начните с «Без модели» или выберите Qwen3 1.7B либо Qwen3.5 4B. Веса модели",
                   "один раз загрузятся с Hugging Face. Во вкладке браузера зарегистрируйтесь",
                   "с вымышленными данными. У каждого участника своя локальная база.", size=10.8)
        self.box(LEFT, 712, RIGHT-LEFT, 53, "#EAF6F5")
        self.block(56, 733,
                   "Чтобы остановить сервер, нажмите «Остановить» или закройте окно запуска.",
                   "Закрытие вкладки браузера оставляет сервер включённым.", size=10.7, color="#12655B")
        self.c.showPage()
        self.update()
        self.test()
        self.c.save()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    directory = cli.parse_args().out
    directory.mkdir(parents=True, exist_ok=True)
    DesktopGuide(directory / "Sverka-User-Guide.pdf").save()
