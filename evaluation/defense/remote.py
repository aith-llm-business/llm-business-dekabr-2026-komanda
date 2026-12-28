"""Ограниченный эксперимент вне HTTP-сервера. Входы и адрес фиксированы."""
from argparse import ArgumentParser
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from http.client import HTTPSConnection
import json
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

from evaluation.run import save_json, fingerprint
from evaluation.stage9.current import measure, SOURCE, ROOT
from review import llm, scope
from review.retrieval import select_lines

HERE = Path(__file__).parent
OUTPUT = HERE / "paired-y.json"
MODELS = ("qwen/qwen4-35b-a3b", "deepseek/deepseek-v4.1-flash")
SET_HASH = "194d74218f95e0068192fed158e4023f279601baed698bf006fcbdbf5a9feca3"
PROBE_HASH = "008fb4877a51a7b36747c1c6883143db821fb068fe225b98acf403ef4c721496"
CODE_HASH = "efcf75583fdacb692a5d2b0d6cc75d50c7f49af3f3adc07be1e18b6910c55d84"
MAX_CALLS = 46
RESERVATION = Decimal("0.008")
LIMIT = Decimal("0.50")


def frozen(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("Изменены данные эксперимента")
    return json.loads(data)


def inputs():
    probe = frozen(ROOT / "examples/02-clean.json", PROBE_HASH)
    cases = frozen(HERE.parent / "series_y/first-pass.json", SET_HASH)
    return [{"id": "probe", "data": probe, "title": probe["title"], "expected": {}, "split": "dev"}] + cases


def request_body(case, model):
    if model not in MODELS or scope.warning_for(case["data"]):
        raise ValueError("Отправка запрещена")
    lines = select_lines(case["data"], max_chars=5200)
    text = "\n".join(f"[{i}] {s}" for i, s in enumerate(lines, 1))
    body = json.dumps({
        "model": model, "temperature": 0, "max_tokens": 384,
        "reasoning": {"enabled": False}, "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": llm.SPEC["instruction"]
            + " Строго один плоский JSON. Поля типа integer: " + ", ".join(llm.FIELDS)
            + ". Остальные ключи и их допустимые строковые значения: "
            + json.dumps(llm.SPEC["roles"]) + ". Не добавляй других ключей."},
                     {"role": "user", "content": text}],
    }, ensure_ascii=False).encode()
    if not lines or len(body) > 5500:
        raise ValueError("Размер сообщения вне лимита")
    return body, lines


def charge(events):
    # Неизвестный результат и даже прерванное соединение занимают полный резерв.
    return sum((Decimal(str(e["usd"])) if e.get("usd") is not None else RESERVATION
                for e in events if e["sent"]), Decimal(0))


def can_send(events):
    return sum(e["sent"] for e in events) < MAX_CALLS and charge(events) + RESERVATION * 3 <= LIMIT


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Повтор поля")
    return dict(pairs)


def parse(response, lines, event):
    usage = response.get("usage") or {}
    for key in ("prompt_tokens", "completion_tokens"):
        number = usage.get(key)
        if type(number) is int and number >= 0:
            event[key] = number
    cost = usage.get("cost")
    if type(cost) in (float, int) and 0 <= cost <= 100:
        event["usd"] = cost
    choice = response["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError("Оборванный ответ")
    decoded = json.loads(choice["message"]["content"], object_pairs_hook=unique)
    roles = llm.SPEC["roles"]
    if not isinstance(decoded, dict) or set(decoded) != set(llm.FIELDS) | set(roles):
        event["format"] = "fields"
        raise ValueError("Структура ответа")
    return llm.interpret(lines, [decoded[k] for k in llm.FIELDS], {k: decoded[k] for k in roles})


def call(case, model, key, event):
    body, lines = request_body(case, model)
    event.update(bytes=len(body), request_sha256=sha256(body).hexdigest())
    conn = HTTPSConnection("disputa.ru", timeout=45)
    try:
        conn.request("POST", "/api/llm/v1/chat/completions", body,
                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        response = conn.getresponse()
        event["http"] = response.status
        if response.status != 200:
            raise ValueError("Ошибка провайдера")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("Слишком длинный ответ")
        hints = parse(json.loads(raw), lines, event)
        event["semantic"] = hints.semantic
        return hints
    finally:
        conn.close()


def run(phase, key):
    if not key.isascii() or not key.isprintable() or " " in key or len(key) < 12:
        raise ValueError("Ключ недоступен")
    if fingerprint([ROOT / file for file in SOURCE]) != CODE_HASH:
        raise ValueError("Изменилась версия кода. Сначала пересмотрите протокол.")
    cases = inputs()
    digest = sha256(Path(__file__).read_bytes()).hexdigest()
    if phase == "probe":
        with OUTPUT.open("x", encoding="utf-8") as file:
            json.dump(dict(script=digest, code=CODE_HASH, dataset=SET_HASH, events=[]), file)
    log = json.loads(OUTPUT.read_bytes())
    if log["script"] != digest or log["code"] != CODE_HASH or log["dataset"] != SET_HASH:
        raise ValueError("Протокол измерения изменён")
    events = log["events"]
    if any(e.get("pending") for e in events):
        raise RuntimeError("Незавершённый запрос. Сверьте расход вручную.")
    if phase == "sample":
        ok = {e["model"] for e in events if e["phase"] == "probe" and e.get("semantic")}
        if ok != set(MODELS):
            raise ValueError("Калибровка не завершена")
    schedule = cases[:1] if phase == "probe" else cases[1:] + [cases[i] for i in (1, 11, 20)]
    for i, case in enumerate(schedule):
        for model in MODELS[::1 if i % 2 == 0 else -1]:
            if any((e["phase"], e["step"], e["model"]) == (phase, i, model) for e in events):
                continue
            sent = not scope.warning_for(case["data"])
            if sent and not can_send(events):
                raise RuntimeError("Остановлено до обращения к провайдеру")
            event = dict(phase=phase, step=i, model=model, id=case["id"], sent=sent, pending=True,
                         started=datetime.now(timezone.utc).isoformat())
            events.append(event)
            save_json(OUTPUT, log)
            def classify(data):
                if data["contract"] != case["data"]["contract"] or not sent or "bytes" in event:
                    raise RuntimeError("Вход не разрешён")
                start = perf_counter()
                try:
                    return call(case, model, key, event)
                except Exception as exc:
                    event["error"] = type(exc).__name__
                    raise RuntimeError("Некорректный ответ") from None
                finally:
                    event["api_ms"] = round((perf_counter() - start) * 1000, 3)

            # Изолированный процесс без БД. Подменяем только провайдер у штатной сборки отчёта.
            with patch.object(llm, "extract", classify), patch.object(llm, "diagnostics",
                    side_effect=lambda: dict(model_id=model, semantic=event.get("semantic"))):
                event["row"] = measure(case, "llm", model)
            event["pending"] = False
            save_json(OUTPUT, log)
            print(model, case["id"], event.get("http"), event.get("usd"), event.get("error", "OK"),
                  "reserved+paid", charge(events), flush=True)
            if sent and (event.get("http") != 200 or event.get("usd", 0) > float(RESERVATION)
                         or (phase == "sample" and event.get("usd") is None)
                         or (phase == "sample" and sum("error" in e for e in events) >= 3)):
                raise RuntimeError("Остановлено для сверки с Disputa")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("probe", "sample"), required=True)
    parser.add_argument("--allow-paid-synthetic-only", action="store_true", required=True)
    args = parser.parse_args()
    if sys.stdin.isatty():
        parser.error("Передайте ключ через защищённый локальный процесс.")
    import msvcrt
    (HERE.parent / ".runs").mkdir(exist_ok=True)
    with (HERE.parent / ".runs" / "remote.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        run(args.phase, sys.stdin.readline().strip())

