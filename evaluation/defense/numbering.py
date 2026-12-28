"""Парный контроль индексов на доступных синтетических договорах серии Y."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

from evaluation.defense import remote
from evaluation.run import save_json
from review import llm, scope
from review.numbering import classify_lines
from review.retrieval import select_lines

HERE = remote.HERE
OLD = Decimal("0.0062240053")
ORIGINAL = remote.request_body
PEERS = (*remote.MODELS, llm.LIGHT)
ELIGIBLE = ("Y01","Y02","Y04","Y05","Y06","Y08","Y09","Y10","Y11","Y12","Y13","Y14","Y15","Y16","Y18","Y19","Y20")


def variant(case, model):
    raw, lines = ORIGINAL(case, model)
    content = json.loads(raw)
    content["messages"][1]["content"] = "\n".join(f"[{i}] {s}" for i,s in enumerate(classify_lines(lines),1))
    return json.dumps(content, ensure_ascii=False).encode(), lines


def previous():
    return sum(remote.charge(json.loads((HERE/file).read_bytes())["events"])
               for file in ("remote-y.json","paired-y.json","direct-z.json"))


def local_call(case, event):
    lines = select_lines(case["data"])
    shown = classify_lines(lines)
    if len("\n".join(lines)) > 1200 or len(set(shown)) != len(shown):
        raise ValueError("Контекст не подходит для сравнения")
    with patch.object(llm, "select_lines", return_value=shown):
        result = llm.extract(case["data"])
    event["runtime"] = llm.diagnostics()
    return llm.Pointers({code: lines[shown.index(q)] for code,q in result.items()}, result.semantic)


def run(key=None):
    cloud = key is not None
    if cloud and (not key.isascii() or not key.isprintable() or " " in key or len(key)<12):
        raise ValueError("Ключ недоступен")
    if previous() != OLD:
        raise ValueError("Расход предыдущих серий изменился")
    for path, digest in [(Path(remote.__file__), "1d96b698b4e4f31d864508ca842e04140824a95ca83524faef63c0f61f0ce5a3"),
                         (HERE.parents[1]/"review/roles.json","89cb994f122d2feabea9706acb4a7e50c0ef4de168d3f622a44461553b4dd85b"),
                         (HERE.parents[1]/"review/numbering.py","d4ffbcbdf804eabff358ca33f118762a7dba972b93713b165bc5f3b44f4cd669")]:
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Изменены файлы эксперимента")
    path = HERE / ("numbering-api.json" if cloud else "numbering-local.json")
    with path.open("x", encoding="utf-8") as file:
        json.dump({},file)
    batch = [c for c in remote.inputs()[1:] if c["id"] in ELIGIBLE]
    if tuple(c["id"] for c in batch) != ELIGIBLE or any(scope.warning_for(c["data"]) for c in batch):
        raise ValueError("Проверка синтетического набора не пройдена")
    os.environ["SVERKA_MODEL"] = llm.LIGHT
    os.environ["SVERKA_THREADS"] = "6"
    log = dict(dataset=remote.SET_HASH, previous=str(OLD), events=[])
    for idx, case in enumerate(batch):
        for model in (remote.MODELS[::1 if idx % 2 == 0 else -1] if cloud else (llm.LIGHT,)):
            events = log["events"]
            if len(events)>=34 or OLD + remote.charge(events) + remote.RESERVATION > remote.LIMIT:
                raise RuntimeError("Остановлено до запроса")
            event = dict(id=case["id"], model=model, sent=cloud, pending=True,
                         started=datetime.now(timezone.utc).isoformat())
            events.append(event)
            save_json(path, log)
            start = time.perf_counter()
            try:
                if cloud:
                    with patch.object(remote, "request_body", variant):
                        hints = remote.call(case, model, key, event)
                else:
                    hints = local_call(case, event)
                event.update(pointers=dict(hints), semantic=hints.semantic)
            except Exception as exc:
                event["error"] = type(exc).__name__
            event.update(ms=round((time.perf_counter()-start)*1000,3), pending=False)
            save_json(path,log)
            print(model,case["id"],event.get("error","OK"),OLD+remote.charge(events),flush=True)
            if (cloud and (event.get("usd") is None or Decimal(str(event["usd"])) > remote.RESERVATION)
                    or sum("error" in e for e in events)>=3):
                raise RuntimeError("Остановлено, проверьте журнал")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-paid-synthetic-only",action="store_true")
    args = parser.parse_args()
    if args.allow_paid_synthetic_only:
        if sys.stdin.isatty():
            parser.error("Нужен изолированный ввод.")
        run(sys.stdin.readline().strip())
    else:
        run()

