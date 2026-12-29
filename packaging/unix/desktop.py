"""Дочерний процесс «Сверки». Только локальный режим, один сокет от окна запуска."""

import os
from pathlib import Path
import socket
import sys
import threading

APP = Path(__file__).resolve().parent
PROFILES = ("rules", "qwen3-1.7b", "qwen3.5-4b")


def configure(data: Path, profile: str) -> None:
    if profile not in PROFILES or not data.is_absolute():
        raise ValueError("Неверные параметры локальной проверки.")
    os.umask(0o077)
    for key in tuple(os.environ):
        if key.startswith(("NODE_", "SVERKA_", "DISPUTA_")):
            del os.environ[key]
    os.environ["SVERKA_MODEL"] = profile
    os.environ["SVERKA_ENCODER"] = "off"
    os.environ["PATH"] = os.pathsep.join([str(APP / "runtime/bin"), "/usr/bin", "/bin"])
    sys.path.insert(0, str(APP))
    from review import llm, run_modes

    run_modes.INSTANCE = data / "instance"
    run_modes.INSTANCE.mkdir(mode=0o700, exist_ok=True)
    run_modes.WORK_DB = run_modes.INSTANCE / "reviews.sqlite3"
    run_modes.DEMO_DB = run_modes.INSTANCE / "demo" / "rehearsal.sqlite3"
    run_modes.COURSE_DB = run_modes.INSTANCE / "course" / "experiments.sqlite3"

    def path(model_id):
        return data / "models" / (llm.MODELS[model_id]["name"] + "-Q4_K_M.gguf")

    llm.model_path = path
    if profile == "rules":
        llm.available = lambda: False
    elif not (APP / "runtime/bin/node").is_file() or not llm.available():
        raise SystemExit(4)


def stop_on_eof(stop):
    # Канал открыт, пока жив родитель. При закрытии окна или падении процесса
    # локальный сервер выполнит штатную остановку, включая завершение llama.cpp.
    try:
        os.read(0, 1)
    finally:
        stop.set()


def main():
    if len(sys.argv) != 4:
        raise SystemExit(2)
    _, descriptor, location, profile = sys.argv
    data = Path(location)
    with socket.socket(fileno=int(descriptor)) as listener:
        host, port = listener.getsockname()
        if host != "127.0.0.1" or listener.type != socket.SOCK_STREAM:
            raise SystemExit(2)
        stop = threading.Event()
        threading.Thread(target=stop_on_eof, args=(stop,), daemon=True).start()
        configure(data, profile)
        from review import run_modes
        from run import main as serve

        sys.argv = ["desktop.py", "--no-browser", "--db", str(run_modes.WORK_DB), "--port", str(port)]
        serve(listener=listener, stop_requested=stop)


if __name__ == "__main__":
    main()
