"""Общее руководство пользователя для выпуска 1.1."""
import argparse
from pathlib import Path
from windows.guide import Guide, BLUE, LEFT, RIGHT, SLATE


class DesktopGuide(Guide):
    headers = ("WINDOWS x64   •   1.0", "macOS   /   LINUX", "ПЕРВАЯ ПРОВЕРКА")

    def save(self):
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
        self.test()
        self.c.save()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    DesktopGuide(cli.parse_args().out / "Sverka-User-Guide.pdf").save()
