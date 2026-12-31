"""Локальное извлечение пунктов. Передаём в llama.cpp только отобранные строки."""
import atexit
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading

from .numbering import classify_lines
from .retrieval import select_lines

ROOT = Path(__file__).resolve().parents[1]
MODELS = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))
LIGHT = "qwen3-1.7b"
DEFAULT = "qwen3.5-4b"
WORKER = ROOT / "review" / "worker.mjs"
FIELDS = ("amount", "payment", "price_change", "acceptance", "act", "confidentiality")
SPEC = json.loads((ROOT / "review" / "roles.json").read_text(encoding="utf-8"))
_lock = threading.RLock()
_process = _responses = _signature = _timer = None
_stats = threading.local()


def model_path(model_id):
    spec = MODELS[model_id]
    return ROOT / "models" / (spec["name"] + "-Q4_K_M.gguf")


def installed(model_id):
    try:
        return model_path(model_id).stat().st_size == MODELS[model_id]["size"]
    except (OSError, KeyError):
        return False


def active_id():
    """Явный выбор при испытаниях исключает подмену отсутствующих весов."""
    chosen = os.getenv("SVERKA_MODEL", "").lower().strip()
    if chosen:
        return chosen
    return DEFAULT if installed(DEFAULT) else LIGHT


def available():
    return bool(shutil.which("node") and installed(active_id())
                and (ROOT / "node_modules" / "node-llama-cpp").is_dir())


def _read_replies(process, replies):
    try:
        for line in process.stdout:
            if line.startswith("{"):
                replies.put(line)
    finally:
        replies.put(None)


def _start(signature):
    global _process, _responses, _signature
    model_id, threads = signature
    environment = {name: value for name, value in os.environ.items()
                   if name.upper() != "DISPUTA_API_KEY"}
    _process = subprocess.Popen(
        ["node", str(WORKER), str(model_path(model_id)), model_id, threads], cwd=ROOT,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        encoding="utf-8", env=environment, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    _signature = signature
    _responses = queue.Queue()
    threading.Thread(target=_read_replies, args=(_process, _responses), daemon=True).start()


@atexit.register
def close():
    global _process, _responses, _signature, _timer
    with _lock:
        if _timer:
            _timer.cancel()
            _timer = None
        if _process is not None:
            if _process.poll() is None:
                _process.kill()
            _process.wait()
            _process.stdin.close()
            _process.stdout.close()
            _process = _signature = _responses = None


def _release_if_idle():
    with _lock:
        if threading.current_thread() is _timer:
            close()


class Pointers(dict):
    """В сериализованный список цитат попадает только текст из входных данных."""
    def __init__(self, pointers, semantic):
        super().__init__(pointers)
        self.semantic = semantic


def interpret(lines, indices, semantic, *, allow_empty=False):
    allowed = SPEC["roles"]
    if not isinstance(semantic, dict) or set(semantic) != set(allowed) or any(
        semantic[k] not in allowed[k] for k in allowed
    ):
        raise RuntimeError("Не удалось проверить смысловую разметку пунктов.")
    return Pointers(_select(lines, indices, allow_empty=allow_empty), dict(semantic))


def _select(lines, indices, *, allow_empty=False):
    if not isinstance(indices, list) or len(indices) != len(FIELDS):
        raise RuntimeError("Нарушена структура ответа модели.")
    selected = {}
    for key, index in zip(FIELDS, indices):
        if type(index) is not int or not 0 <= index <= len(lines):
            raise RuntimeError("Модель вернула недопустимый номер строки.")
        if index:
            selected[key] = lines[index - 1]
    if not selected and not allow_empty:
        raise RuntimeError("Модель не смогла сопоставить пункты с условиями.")
    return selected


def diagnostics():
    return getattr(_stats, "last", {}).copy()


def _request(data, model_id, *, fragments=None):
    threads = os.getenv("SVERKA_THREADS", "6")
    signature = (model_id, threads if threads in map(str, range(1, 11)) else "6")
    if _process is None or _process.poll() is not None or signature != _signature:
        close()
        _start(signature)
    for budget in (5200, 2500, 1200):
        if fragments is None:
            lines = select_lines(data, max_chars=budget)
        else:
            # В автоматическом режиме не расширяем выборку даже при повторе.
            # Не обрезаем пункт посередине, чтобы не потерять оговорку.
            lines = []
            remaining = budget + 1
            for line in fragments:
                if len(line) + 1 <= remaining:
                    lines.append(line)
                    remaining -= len(line) + 1
        if not lines:
            raise RuntimeError("Не найдено пунктов для проверки.")
        # У 1.7B одна нумерация уменьшила путаницу между пунктом и индексом.
        # Индекс ответа всегда обращается к исходной строке для цитирования.
        shown = classify_lines(lines) if model_id == LIGHT else lines
        _stats.last["single_numbering"] = shown != lines
        _process.stdin.write(json.dumps(shown, ensure_ascii=False) + "\n")
        _process.stdin.flush()
        raw = _responses.get(timeout=100)
        if not raw:
            raise OSError("worker exited")
        response = json.loads(raw)
        if not isinstance(response, dict):
            raise ValueError("invalid response")
        if response.get("error") == "context":
            continue
        if response.get("error"):
            raise RuntimeError("Не удалось получить структурированный ответ модели.")
        _stats.last.update(tokens=response.get("tokens"), peak_kib=response.get("peak_kib"),
                           selected_lines=len(lines))
        # Нули у всех тем допустимы только для выборочных фрагментов.
        # Вся проверка договора с пустой разметкой по-прежнему считается сбоем.
        if "semantic" not in response:
            return _select(lines, response.get("indices"), allow_empty=fragments is not None)
        result = interpret(lines, response.get("indices"), response["semantic"],
                           allow_empty=fragments is not None)
        _stats.last.update(semantic=result.semantic, generated=response.get("generated"))
        return result
    raise RuntimeError("Не удалось уложить фрагменты договора в контекст модели.")


def explain(question, passages):
    """Диалог без истории между запросами. Используем общий слот локальной модели."""
    global _timer
    if not available() or not _lock.acquire(timeout=2):
        return None
    try:
        if _timer:
            _timer.cancel()
        threads = os.getenv("SVERKA_THREADS", "6")
        signature = (active_id(), threads if threads in map(str, range(1, 11)) else "6")
        if _process is None or _process.poll() is not None or signature != _signature:
            close()
            _start(signature)
        _process.stdin.write(json.dumps(dict(question=question, passages=passages), ensure_ascii=False) + "\n")
        _process.stdin.flush()
        response = json.loads(_responses.get(timeout=98) or "{}")
        return response if isinstance(response, dict) else None
    except (queue.Empty, OSError, ValueError, RuntimeError):
        close()
        return None
    finally:
        if _process is not None:
            _timer = threading.Timer(120, _release_if_idle)
            _timer.daemon = True
            _timer.start()
        _lock.release()


def extract(data=None, *, fragments=None):
    global _timer
    _stats.last = {}
    if (data is None) == (fragments is None):
        raise ValueError("Нужен либо договор, либо отобранные пункты.")
    if not available():
        raise RuntimeError("Локальная модель недоступна.")
    if not _lock.acquire(timeout=3):
        raise RuntimeError("Локальная модель занята другой проверкой.")
    try:
        if _timer:
            _timer.cancel()
        key = active_id()
        # При явном SVERKA_MODEL тестируем только указанную модель.
        order = [key]
        if key != LIGHT and not os.getenv("SVERKA_MODEL") and installed(LIGHT):
            order.append(LIGHT)
        for candidate in order:
            _stats.last = {"model_id": candidate, "reserve": candidate != key}
            try:
                if fragments is not None:
                    return _request(data, candidate, fragments=fragments)
                return _request(data, candidate)
            except (queue.Empty, OSError, ValueError, RuntimeError) as exc:
                close()
                if candidate == order[-1]:
                    raise RuntimeError("Не удалось завершить локальную проверку с ИИ.") from exc
    finally:
        if _process is not None:
            _timer = threading.Timer(120, _release_if_idle)
            _timer.daemon = True
            _timer.start()
        _lock.release()
