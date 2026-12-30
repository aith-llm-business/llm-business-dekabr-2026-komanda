"""Проверка сохранённой разметки и сравнение с тем же движком без указателей."""
import hashlib
import json
from pathlib import Path
import sys

SITE = Path(__file__).resolve().parents[1] / "site"
DATA = SITE / "data"
sys.path.insert(0, str(SITE))
from sverka.engine import analyze


class Pointers(dict):
    def __init__(self, record):
        super().__init__(record["hints"])
        self.semantic = record["semantic"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def labels(items):
    return sorted((item["code"], item["kind"], item["risk"]) for item in items)


def check(path):
    index = read(path)
    if set(index) != {f"{i:02}" for i in range(1, 7)}:
        raise ValueError("Разметка должна включать шесть комплектов.")
    total = inputs = outputs = matches = 0
    for key, record in sorted(index.items()):
        data = read(DATA / f"{key}.json")
        payload = json.dumps([data[k] for k in ("contract", "template", "policy")],
                             ensure_ascii=False).encode("utf-8")
        if hashlib.sha256(payload).hexdigest() != record["sha256"]:
            raise ValueError(f"{key} — изменилась редакция документов")
        hints = Pointers(record)
        lines = {line.strip() for line in data["contract"].splitlines() if line.strip()}
        if not hints or any(text not in lines for text in hints.values()):
            raise ValueError(f"{key} — указатель вне договора")
        total += len(hints)
        inputs += record["input_tokens"]
        outputs += record["output_tokens"]
        guided, plain = analyze(data, hints), analyze(data)
        same = labels(guided) == labels(plain)
        matches += same
        print(key, "подсказок", len(hints), "замечаний с ними и без",
              len(guided), len(plain), "совпадают код, тип и риск", "да" if same else "нет")
        if guided != plain:
            print(json.dumps({"с подсказками": guided, "без подсказок": plain},
                             ensure_ascii=False, indent=2))
    print(f"Указателей {total}, входных токенов {inputs}, выходных {outputs}.")
    print(f"Одинаковый состав замечаний в {matches} из {len(index)} случаев.")


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else DATA / "hints.json")
