"""Неизменяемые зависимости старых журналов. Новые замеры используют review/."""
from hashlib import sha256
from pathlib import Path

ENGINE = Path(__file__).parent / "source" / "engine.py"


def engine_hash():
    return sha256(b"".join(ENGINE.with_name(f).read_bytes() for f in (
        "engine.py", "amounts.py", "retrieval.py"))).hexdigest()


def adapter_hash():
    return sha256(b"".join(ENGINE.with_name(f).read_bytes() for f in (
        "llm.py", "worker.mjs", "retrieval.py"))).hexdigest()
