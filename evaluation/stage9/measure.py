"""Воспроизводимый запуск контрольной серии W с новыми вызовами локальной модели."""
from hashlib import sha256
from pathlib import Path
import argparse

from evaluation.run import read_cases, save_json, benchmark, active_engine_hash, adapter_hash
from review import llm

HERE = Path(__file__).parent
LOCK = "b1dddccdc4efe15245109a2a60e091d2562bceb7bca2824aa3ddf6a9aab4a19d"


def measure(model, directory):
    path = HERE / "holdout.json"
    if sha256(path.read_bytes()).hexdigest() != LOCK:
        raise ValueError("Разметка или входы серии W изменились.")
    start = active_engine_hash(), adapter_hash()
    output = directory / (model + ".json")
    if output.exists():
        raise FileExistsError("Для повтора укажите новый каталог через --out.")
    try:
        report = benchmark(read_cases(path), True, model, True)
    finally:
        llm.close()
    if start != (active_engine_hash(), adapter_hash()):
        raise RuntimeError("Алгоритм изменился во время замера.")
    save_json(output, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--model",choices=llm.MODELS, default=llm.DEFAULT)
    args = parser.parse_args()
    measure(args.model,args.out)
