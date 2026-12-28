"""План и сводка очного пилота «Сверки» на локальных материалах."""

import argparse
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from math import ceil, isfinite
from pathlib import Path
import re
from statistics import mean, median


MODES = ("вручную", "правила", "гибрид")
OUTCOMES = ("готово", "готово после ручной проверки", "не завершено")
PEOPLE = ("У1", "У2", "У3")
ORDER = (
    (0, 1, 2), (1, 2, 0), (2, 0, 1),
    (0, 2, 1), (2, 1, 0), (1, 0, 2),
)
PREFIX = ("участник", "договор", "способ", "порядок")
FIELDS = (
    *PREFIX, "начало_мск", "решение_мск", "длительность_сек",
    "ожидание_модели_сек", "число_повторов", "состояние",
    "замечания_по_эталону", "пропуски", "критические_пропуски",
    "ложные_замечания", "ручные_правки", "стоимость_руб",
    "решение", "пояснение",
)
QUALITY = (
    "замечания_по_эталону", "пропуски", "критические_пропуски",
    "ложные_замечания", "ручные_правки",
)
MOSCOW = timezone(timedelta(hours=3))


def schedule(cases, destination):
    """Отдать каждому участнику свой порядок и входы без эталона."""
    if not isinstance(cases, list):
        raise ValueError("Нужен массив договоров.")
    count = len(cases)
    if count < 6 or count % 6:
        raise ValueError("Для сбалансированного плана нужно число договоров, кратное шести.")
    if any(not isinstance(case, dict) or not isinstance(case.get("id"), str)
           or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,49}", case["id"])
           or not isinstance(case.get("data"), dict) or set(case["data"]) != {
               "title", "contract", "template", "policy", "deal"
           } for case in cases):
        raise ValueError("Проверьте идентификаторы и четыре входа договоров.")
    if len({case["id"] for case in cases}) != count:
        raise ValueError("Договоры в плане должны различаться.")

    orders = {}
    rows = []
    step = count // len(PEOPLE)
    for position, person in enumerate(PEOPLE):
        order = []
        for slot in range(count):
            index = (slot + step * position) % count
            case = cases[index]
            mode = MODES[ORDER[index % len(ORDER)][position]]
            row = dict(zip(PREFIX, (person, case["id"], mode, slot + 1)))
            rows.append(row)
            order.append({**row, "входы": case["data"]})
        orders[person] = order

    destination.mkdir(parents=True, exist_ok=False)
    for person, order in orders.items():
        path = destination / (person + ".json")
        path.write_text(json.dumps(order, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    with (destination / "журнал.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)


def _number(row, key, *, integer=False, optional=False):
    text = row[key].strip()
    if optional and not text:
        return None
    try:
        value = Decimal(text.replace(",", "."))
        if not value.is_finite() or not 0 <= value <= 1_000_000_000:
            raise ValueError
        if integer and value != value.to_integral_value():
            raise ValueError
        return int(value) if integer else float(value)
    except (InvalidOperation, ValueError):
        raise ValueError(f"В поле «{key}» нужно неотрицательное число.") from None


def _time(value):
    try:
        result = datetime.fromisoformat(value.strip())
    except ValueError:
        raise ValueError("Укажите местное время МСК с датой и секундами.") from None
    if "T" not in value and " " not in value:
        raise ValueError("Укажите местное время МСК с датой и секундами.")
    if result.tzinfo is None:
        return result.replace(tzinfo=MOSCOW)
    if result.utcoffset() != MOSCOW.utcoffset(None):
        raise ValueError("Укажите время МСК со смещением +03:00.")
    return result


def _measured(row):
    outcome = row["состояние"].strip()
    if outcome not in OUTCOMES:
        raise ValueError("Выберите состояние из перечисленных в протоколе.")
    if outcome == OUTCOMES[1] and row["способ"] == MODES[0]:
        raise ValueError("Ручной режим не считается дополнительным резервным способом.")
    started, ended = (_time(row[field]) for field in ("начало_мск", "решение_мск"))
    elapsed = (ended - started).total_seconds()
    if not 0 < elapsed <= 86400:
        raise ValueError("Длительность должна быть больше нуля и не превышать сутки.")
    recorded = _number(row, "длительность_сек", optional=True)
    if recorded is not None and abs(recorded - elapsed) > 1:
        raise ValueError("Длительность расходится с отметками начала и окончания.")
    wait = _number(row, "ожидание_модели_сек")
    if wait > elapsed or row["способ"] != "гибрид" and wait:
        raise ValueError("Ожидание модели допустимо в гибриде и входит в общее время.")
    cost = _number(row, "стоимость_руб")
    repeats = _number(row, "число_повторов", integer=True)
    complete = outcome != OUTCOMES[2]
    quality = None
    if complete:
        if not row["решение"].strip():
            raise ValueError("Укажите решение по завершённому договору.")
        expected, missed, critical, false, edits = (_number(row, field, integer=True) for field in QUALITY)
        if not critical <= missed <= expected:
            raise ValueError("Число пропусков или критических пропусков превышает эталон.")
        quality = dict(expected=expected, missed=missed, critical=critical, false=false, edits=edits)
    elif any(row[field].strip() for field in (*QUALITY, "решение")):
        raise ValueError("Для незавершённой задачи поля оценки решения оставьте пустыми.")
    if outcome != OUTCOMES[0] and not row["пояснение"].strip():
        raise ValueError("Кратко опишите причину сбоя или резервной ручной проверки.")
    return dict(outcome=outcome, time=elapsed, wait=wait, cost=cost,
                repeats=repeats, quality=quality)


def _rows(stream):
    reader = csv.DictReader(stream, delimiter=";")
    if reader.fieldnames != list(FIELDS):
        raise ValueError("Сохраните столбцы и точку с запятой из шаблона.")
    seen_case_method, seen_person_case, seen_person_order = set(), set(), set()
    rows = []
    for line, row in enumerate(reader, 2):
        try:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Проверьте число столбцов.")
            person, case, mode, order = (row[key].strip() for key in PREFIX)
            if not person or not case or mode not in MODES or not order.isdecimal() or int(order) < 1:
                raise ValueError("Проверьте участника, договор, способ и порядок.")
            for key, seen in (
                ((case, mode), seen_case_method), ((person, case), seen_person_case),
                ((person, int(order)), seen_person_order)
            ):
                if key in seen:
                    raise ValueError("Повторился договор для участника, способа или места в очереди.")
                seen.add(key)
            observed = any(row[key].strip() for key in FIELDS[len(PREFIX):])
            rows.append((case, mode, _measured({**row, "способ": mode}) if observed else None))
        except ValueError as error:
            raise ValueError(f"Строка {line}. {error}") from None
    if not rows:
        raise ValueError("Журнал пуст. Сначала сформируйте план пилота.")
    return rows


def _cost(successes, spent_time, spent_direct, hourly):
    return round((spent_time / 3600 * hourly + spent_direct) / successes, 2) if successes else None


def _summary(rows, hourly):
    attempts = [row for row in rows if row is not None]
    complete = [row for row in attempts if row["quality"] is not None]
    times = sorted(row["time"] for row in attempts)
    true = sum(row["quality"]["expected"] - row["quality"]["missed"] for row in complete)
    false = sum(row["quality"]["false"] for row in complete)
    missed = sum(row["quality"]["missed"] for row in complete)
    critical = sum(row["quality"]["critical"] for row in complete)
    denominator = 2 * true + missed + false
    return dict(
        planned=len(rows), measured=len(attempts), completed=len(complete),
        fallback=sum(row["outcome"] == OUTCOMES[1] for row in complete),
        unfinished=len(attempts) - len(complete),
        median_seconds=round(median(times), 2) if times else None,
        p95_seconds=times[ceil(.95 * len(times)) - 1] if times else None,
        mean_model_wait_seconds=round(mean(row["wait"] for row in attempts), 2) if times else None,
        repeats=sum(row["repeats"] for row in attempts),
        corrections=sum(row["quality"]["edits"] for row in complete),
        true=true, false=false, missed=missed, critical_missed=critical,
        recall=round(true / (true + missed), 4) if true + missed else None,
        precision=round(true / (true + false), 4) if true + false else None,
        f1=round(2 * true / denominator, 4) if denominator else None,
        labor_minutes_per_completion=round(sum(times) / (60 * len(complete)), 4) if complete else None,
        direct_cost_rub_per_completion=round(sum(row["cost"] for row in attempts) / len(complete), 4) if complete else None,
        cost_rub_per_completion=_cost(len(complete), sum(times), sum(row["cost"] for row in attempts), hourly),
    )


def summarize(stream, hourly):
    if not isfinite(hourly) or hourly < 0:
        raise ValueError("Ставка должна быть неотрицательной и конечной.")
    rows = _rows(stream)
    groups = {mode: {} for mode in MODES}
    references = {}
    for case, mode, measurement in rows:
        groups[mode][case] = measurement
        if measurement and measurement["quality"]:
            expected = measurement["quality"]["expected"]
            if case in references and expected != references[case]:
                raise ValueError(f"Для договора {case} эталон отличается между способами.")
            references[case] = expected

    matched = sorted(set.intersection(*(set(group) for group in groups.values())))
    paired = [case for case in matched if all(
        group[case] and group[case]["quality"] is not None for group in groups.values()
    )]
    return {
        "hourly_rub_assumption": hourly,
        "planned_contracts_with_all_three_modes": len(matched),
        "completed_contracts_with_all_three_modes": len(paired),
        "unmeasured_protocol_rows": sum(row is None for _, _, row in rows),
        "methods": {mode: _summary(list(group.values()), hourly) for mode, group in groups.items()},
        "difference_from_manual_on_completed_pairs": {
            mode: {
                "median_saved_seconds": round(median(
                    groups[MODES[0]][case]["time"] - groups[mode][case]["time"] for case in paired
                ), 2) if paired else None,
                "median_delta_direct_cost_rub": round(median(
                    groups[mode][case]["cost"] - groups[MODES[0]][case]["cost"] for case in paired
                ), 2) if paired else None,
            }
            for mode in MODES[1:]
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Сравнить ручную, гибридную и проверку по правилам.")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("schedule", help="Подготовить план и входы без эталона.")
    plan.add_argument("--cases", type=Path, required=True)
    plan.add_argument("--out", type=Path, required=True)
    report = commands.add_parser("summarize", help="Подвести итоги заполненного журнала.")
    report.add_argument("journal", type=Path)
    report.add_argument("--hourly", type=float, required=True)
    args = parser.parse_args()
    try:
        if args.command == "schedule":
            schedule(json.loads(args.cases.read_text(encoding="utf-8-sig")), args.out)
            print("План и три комплекта входов подготовлены.")
        else:
            with args.journal.open(encoding="utf-8-sig", newline="") as stream:
                print(json.dumps(summarize(stream, args.hourly), ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
