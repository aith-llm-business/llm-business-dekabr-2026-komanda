"""Команда для получения контекста по одному запросу."""

import argparse
import json
from pathlib import Path

from . import load_corpus, retrieve

DEFAULT_CORPUS = Path(__file__).resolve().parents[1] / "data" / "corpus.json"


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать контекст для проверки договора.")
    parser.add_argument("query", help="Вопрос сотрудника о договоре.")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS, help="Путь к корпусу JSON.")
    parser.add_argument("--k", type=int, default=5, help="Максимальное число фрагментов.")
    args = parser.parse_args()
    try:
        result = retrieve(args.query, load_corpus(args.corpus), args.k)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
