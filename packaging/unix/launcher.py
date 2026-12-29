"""Окно запуска локальной «Сверки» для macOS и Linux."""

import argparse
import contextlib
import fcntl
import http.client
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk

APP = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 18741
MODES = {
    "rules": ("Без модели", "Только правила", "Без загрузки"),
    "qwen3-1.7b": ("Qwen3 1.7B", "Правила и локальный ИИ", "1,11 ГБ"),
    "qwen3.5-4b": ("Qwen3.5 4B", "Правила и локальный ИИ", "2,74 ГБ"),
}
BLUE, INK, SLATE, LINE = "#2857D6", "#162849", "#4B617F", "#D5DFEF"
PAPER, CLOUD, ICE = "#FFFFFF", "#F8FAFE", "#EAF1FF"
FONT = "Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans"
URL = f"http://{HOST}:{PORT}/"


def user_folder():
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Sverka"
    location = Path(os.environ.get("XDG_DATA_HOME", ""))
    return (location if location.is_absolute() else Path.home() / ".local/share") / "sverka"


def preferred(data):
    config = data / "profile.txt"
    try:
        if not config.is_symlink() and config.stat().st_size < 32:
            name = config.read_text("utf8").strip()
            if name in MODES:
                return name
    except (OSError, UnicodeError):
        pass
    return "rules"


def remember(data, profile):
    with tempfile.NamedTemporaryFile(dir=data, delete=False) as output:
        output.write((profile + "\n").encode())
    os.replace(output.name, data / "profile.txt")


@contextlib.contextmanager
def exclusive(data):
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    if data.is_symlink() or data.stat().st_uid != os.getuid():
        raise RuntimeError("Выберите личную папку для хранения данных.")
    data.chmod(0o700)
    for name in ("instance", "models"):
        if (data / name).is_symlink():
            raise RuntimeError("Уберите символическую ссылку из папки данных Сверки.")
    fd = os.open(data / "launcher.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Сверка уже запущена. Откройте её окно управления.") from None
        yield


def open_browser():
    # Не передаём системному браузеру библиотеки встроенного рантайма.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("DYLD_", "LD_", "PYTHON", "TCL_", "TK_", "DISPUTA_"))}
    tool = "/usr/bin/open" if sys.platform == "darwin" else "/usr/bin/xdg-open"
    subprocess.Popen([tool, URL], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True, env=env)


def ready(port, profile):
    connection = http.client.HTTPConnection(HOST, port, timeout=0.8)
    try:
        connection.request("GET", "/api/status")
        with connection.getresponse() as result:
            if result.status != 200 or result.getheader("X-Sverka") != "1":
                return False
            return json.loads(result.read(2048)).get("model") is (profile != "rules")
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        connection.close()


def shutdown(child):
    if child.stdin:
        child.stdin.close()
    try:
        return child.wait(timeout=20)
    except subprocess.TimeoutExpired:
        # Дочерняя сессия принадлежит только нашему запуску.
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, sig)
            try:
                return child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                continue
        raise RuntimeError("Сервер не отвечает. Проверьте процессы Сверки.")


def serve(data, profile, stop, send, smoke):
    # Сокет создаём до запуска дочернего процесса и удерживаем до выхода.
    # Чужая программа не сможет занять адрес между проверкой и открытием вкладки.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((HOST, 0 if smoke else PORT))
            listener.listen()
        except OSError:
            raise RuntimeError(f"Порт {PORT} занят. Закройте другую копию Сверки и повторите запуск.") from None
        port = listener.getsockname()[1]
        fd = listener.fileno()
        python = APP / "runtime/bin/python3"
        cmd = [python, "-I", "-B", "-X", "utf8", APP / "desktop.py", str(fd), data, profile]
        child = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=None if smoke else subprocess.DEVNULL, cwd=APP,
                                 pass_fds=(fd,), start_new_session=True)
        try:
            started = False
            end = time.monotonic() + 90
            while not stop.wait(0.20):
                if child.poll() is not None:
                    if child.returncode == 4:
                        raise RuntimeError("Модель недоступна. Проверьте установку или выберите «Без модели».")
                    keyring = "связку ключей" if sys.platform == "darwin" else "хранилище паролей Secret Service"
                    raise RuntimeError("Сервер остановлен. Проверьте доступ к папке данных "
                                       f"и разблокируйте {keyring}.")
                if not started:
                    if ready(port, profile) and child.poll() is None and not stop.is_set():
                        if not smoke:
                            remember(data, profile)
                        started = True
                        send("ready")
                    elif time.monotonic() > end:
                        raise RuntimeError("Запуск занял больше 90 секунд. Проверьте доступ к хранилищу.")
        finally:
            result = shutdown(child)
        if result != 0:
            raise RuntimeError("Не удалось штатно завершить работу сервера.")


def run(data, profile, stop, events, smoke, weights_path):
    def send(kind, *details):
        events.put((kind, details))

    def progress(done, total):
        send("progress", done, total)

    try:
        with exclusive(data):
            if profile != "rules":
                if smoke:
                    if not weights_path:
                        raise RuntimeError("Для теста с моделью укажите --weights.")
                    (data / "models").symlink_to(weights_path.resolve(strict=True), target_is_directory=True)
                else:
                    from weights import ensure
                    ensure(APP, data, profile, progress, stop)
            if not stop.is_set():
                send("starting")
                serve(data, profile, stop, send, smoke)
    except Exception as error:
        if smoke:
            import traceback
            traceback.print_exc()
        if not stop.is_set() or smoke:
            text = str(error) if isinstance(error, RuntimeError) else (
                "Не удалось запустить Сверку. Проверьте папку данных и свободное место.")
            send("error", text)
    finally:
        send("done")

def label(parent, text, size, color=INK, bold=False, **kwargs):
    return tk.Label(parent, text=text, fg=color, bg=parent.cget("bg"),
                    font=(FONT, -size, "bold" if bold else "normal"), **kwargs)


class Control:
    """Кнопка и переключатель со штатным фокусом и доступом с клавиатуры."""

    def __init__(self, parent, command):
        self.command = command
        self.box = tk.Frame(parent, bg=PAPER, highlightthickness=1,
                            highlightbackground=LINE, highlightcolor=BLUE, takefocus=True)
        self.active = True
        self.box.bind("<Return>", self.activate)
        self.box.bind("<space>", self.activate)

    def bind(self):
        for widget in [self.box, *self.box.winfo_children()]:
            widget.bind("<Button-1>", self.activate)

    def activate(self, event):
        if self.active:
            self.box.focus_set()
            self.command()

    def style(self, enabled, bg, border):
        self.active = enabled
        self.box.configure(bg=bg, cursor="hand2" if enabled else "", takefocus=enabled,
                           highlightbackground=border, highlightcolor=INK)
        for widget in self.box.winfo_children():
            widget.configure(bg=bg)


class Button(Control):
    def __init__(self, parent, command):
        super().__init__(parent, command)
        self.text = label(self.box, "", 14, bold=True)
        self.text.pack(padx=18, pady=10)
        self.bind()

    def update(self, text, enabled=True, primary=False):
        bg = BLUE if enabled and primary else PAPER if enabled else CLOUD
        self.style(enabled, bg, BLUE if enabled and primary else LINE)
        self.text.configure(text=text, fg=PAPER if primary and enabled else INK if enabled else SLATE)


class Window:
    def __init__(self, root, data, smoke, weights_path):
        self.root, self.data, self.smoke, self.weights = root, data, smoke, weights_path
        self.profile = os.getenv("SVERKA_MODEL", "rules") if smoke else preferred(data)
        if self.profile not in MODES:
            raise ValueError("Недопустимый профиль локальной проверки.")
        self.stop = threading.Event()
        self.events = SimpleQueue()
        self.busy = self.running = self.closing = self.failure = False
        self.tested = False
        root.title("Сверка")
        root.configure(bg=CLOUD)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("tk::mac::Quit", self.close)
        root.bind("<Escape>", lambda event: self.close())
        root.bind("<Command-w>" if sys.platform == "darwin" else "<Control-q>",
                  lambda event: self.close())

        banner = tk.Frame(root, bg=PAPER)
        banner.pack(fill="x")
        logo = tk.Canvas(banner, bg=PAPER, width=38, height=39, highlightthickness=0)
        logo.pack(side="left", padx=(24, 8), pady=14)
        logo.create_rectangle(1, 7, 26, 37, width=0, fill="#87B8FF")
        logo.create_rectangle(7, 1, 36, 32, width=0, fill=BLUE)
        for line in [(14, 9, 29, 9), (14, 14, 21, 14), (17, 21, 21, 25, 30, 17)]:
            logo.create_line(*line, width=2.5, capstyle="round", fill=PAPER)
        label(banner, "Сверка", 22, bold=True).pack(side="left")
        label(banner, "Локальная проверка договоров", 13, SLATE).pack(side="right", padx=24)
        tk.Frame(root, height=1, bg=LINE).pack(fill="x")
        panel = tk.Frame(root, bg=CLOUD, width=534)
        panel.pack(fill="x", padx=24, pady=19)
        label(panel, "Как проверять договоры", 19, bold=True).pack(anchor="w", pady=(0, 10))
        self.choices = {}
        for profile, (name, subtitle, volume) in MODES.items():
            choice = Control(panel, lambda key=profile: self.select(key))
            choice.box.pack(fill="x", pady=3)
            spot = tk.Canvas(choice.box, width=20, height=20, highlightthickness=0)
            spot.grid(row=0, column=0, rowspan=2, padx=(14, 12))
            label(choice.box, name, 15, bold=True).grid(row=0, column=1, sticky="w", pady=(9, 0))
            label(choice.box, subtitle, 13, SLATE).grid(row=1, column=1, sticky="w", pady=(2, 9))
            label(choice.box, volume, 13, SLATE).grid(row=0, column=2, rowspan=2, sticky="e", padx=15)
            choice.box.columnconfigure(2, weight=1)
            choice.bind()
            self.choices[profile] = (choice, spot)

        self.note = label(panel, "", 13, SLATE, wraplength=480, justify="left", anchor="w", height=3)
        self.note.pack(fill="x", pady=(6, 4))
        self.progress = ttk.Progressbar(panel, maximum=100, length=492)
        self.progress.pack(fill="x")
        tk.Frame(root, height=1, bg=LINE).pack(fill="x")
        actions = tk.Frame(root, bg=PAPER)
        actions.pack(fill="x")
        self.action = Button(actions, self.primary)
        self.action.box.pack(side="right", padx=(0, 24), pady=16)
        self.secondary = Button(actions, self.alternate)
        self.secondary.box.pack(side="right", padx=10)
        self.select(self.profile)
        self.action.box.focus_set()
        root.after(100, self.tick)
        if smoke:
            root.after(100, self.start)

    def select(self, key):
        self.profile = key
        for mode, (choice, spot) in self.choices.items():
            picked = mode == key
            choice.style(not self.busy, ICE if picked else PAPER, BLUE if picked else LINE)
            spot.delete("all")
            spot.create_oval(2, 2, 18, 18, outline=BLUE if picked else "#B3C0D4", width=2, fill=PAPER)
            if picked:
                spot.create_oval(6, 6, 14, 14, outline="", fill=BLUE)
        if not self.busy:
            self.secondary.update("Закрыть")
            self.action.update("Запустить", primary=True)
            self.status("Сверка откроется в браузере. Для проверки по правилам интернет не нужен."
                        if key == "rules" else
                        "При первом запуске модель загрузится с Hugging Face. Проверка документов выполняется на этом компьютере.")

    def status(self, text, color=SLATE):
        self.note.configure(text=text, fg=color)
        if self.smoke:
            print(text, flush=True)

    def primary(self):
        if self.running and not self.smoke:
            try:
                open_browser()
            except OSError:
                self.status("Не удалось открыть браузер. Перейдите по адресу " + URL, "#9C4317")
        elif not self.busy:
            self.start()

    def start(self):
        self.busy, self.failure = True, False
        self.stop.clear()
        self.select(self.profile)
        self.status("Подготавливаем проверку…")
        self.secondary.update("Отмена")
        self.action.update("Запуск…", enabled=False)
        self.progress.configure(mode="indeterminate")
        self.progress.start(18)
        threading.Thread(target=run, args=(self.data, self.profile, self.stop, self.events,
                                           self.smoke, self.weights), daemon=False).start()

    def alternate(self):
        if not self.busy:
            self.close()
            return
        self.stop.set()
        self.running = False
        self.status("Завершаем работу…")
        self.action.update("Подождите", enabled=False)
        self.secondary.update("Остановка…", enabled=False)

    def close(self):
        self.closing = True
        if self.busy:
            self.alternate()
        else:
            self.root.destroy()

    def handle(self, kind, details):
        if kind == "error":
            self.failure = details[0]
        if kind == "done":
            self.progress.stop()
            self.progress.configure(value=0, mode="determinate")
            self.busy, self.running = False, False
            if self.closing or self.smoke:
                if self.failure:
                    self.status(self.failure, "#9C4317")
                self.root.destroy()
                return
            self.select(self.profile)
            if self.failure:
                self.status(self.failure, "#9C4317")
            return
        if self.stop.is_set():
            return
        if kind == "progress":
            done, total = details
            self.progress.stop()
            self.progress.configure(mode="determinate", value=100 * done / max(1, total))
            self.status(f"Подготовка модели · {done / 1e6:.0f} из {total / 1e6:.0f} МБ")
        if kind == "starting":
            self.status("Запускаем локальный сервер…")
            self.progress.configure(mode="indeterminate")
            self.progress.start(18)
        if kind == "ready":
            self.running = self.tested = True
            self.progress.stop()
            self.progress.configure(mode="determinate", value=100)
            self.status("Сервер готов." if self.smoke else f"Сверка работает по адресу {URL}\nЧтобы завершить работу, закройте это окно.", "#137453")
            self.secondary.update("Остановить")
            self.action.update("Открыть в браузере", primary=True)
            if self.smoke:
                self.close()
            else:
                self.primary()

    def tick(self):
        try:
            while True:
                kind, details = self.events.get_nowait()
                self.handle(kind, details)
                if kind == "done" and (self.smoke or self.closing):
                    return
        except Empty:
            self.root.after(100, self.tick)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--weights", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.umask(0o077)
    sys.path.insert(0, str(APP))
    with contextlib.ExitStack() as stack:
        data = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="sverka-check-"))) if args.smoke else user_folder()
        root = tk.Tk(className="Sverka")
        if args.smoke:
            root.withdraw()
        window = Window(root, data, args.smoke, args.weights)
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: root.after_idle(window.close))
        try:
            root.mainloop()
        finally:
            window.stop.set()
        return int(args.smoke and (not window.tested or bool(window.failure)))


if __name__ == "__main__":
    raise SystemExit(main())
