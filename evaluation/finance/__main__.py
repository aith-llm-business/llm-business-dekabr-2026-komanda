"""Пересчитать сценарии в отдельной папке или проверить сохранённые результаты."""

import argparse
import csv
from dataclasses import replace
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from html import escape
from io import StringIO
import json
from math import ceil
from pathlib import Path

from .model import Scenario, calculate

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "assumptions.json"


def cases(path=INPUTS):
    data = json.loads(path.read_text(encoding="utf-8"))
    main = {name: Scenario(**data["base"], **row) for name, row in data["cases"].items()}
    stress = [replace(main[key], label=name, **changes) for name, key, changes in data["sensitivity"]]
    return main, stress


def fmt(value, digits=0, grouping=True):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "да" if value else "нет"
    if not isinstance(value, (Fraction, int)):
        return str(value)
    amount = Decimal(value.numerator) / Decimal(value.denominator)
    rounded = amount.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return f"{rounded:,.{digits}f}".replace(",", " " if grouping else "").replace(".", ",")


def table(headers, columns, rows):
    result = ["| " + " | ".join(headers) + " |",
              "| --- |" + " ---: |" * (len(headers) - 1)]
    for row in rows:
        result.append("| " + " | ".join(fmt(row[k], n).replace("|", "&#124;") for k, n in columns) + " |")
    return "\n".join(result)


def markdown(rows, stress, *, standalone=False):
    guide = ("Формулы приведены в `docs/economics.md` проекта" if standalone
             else "[Формулы и интерпретация](../../docs/economics.md)")
    chart = table(
        ["Сценарий", "Мес.", "Поток в мес.", "Порог в мес.", "Проект, ₽", "С трудом, ₽/договор",
         "Эффект, ₽", "ROI, %", "Окупаемость, мес."],
        [("scenario", 0), ("months", 0), ("volume", 0), ("threshold", 0),
         ("project_total_rub", 0), ("full_unit_rub", 2), ("net_rub", 0),
         ("roi_pct", 1), ("payback_months", 1)], rows)
    first = [row for row in rows if row["months"] == 12]
    capacity = table(
        ["Сценарий", "Попыток в мес.", "Ручной возврат", "Мин/договор", "Часов высвобождено в мес.",
         "Вручную", "Сотрудники с сервисом", "Вычисления", "Узлов нужно"],
        [("scenario", 0), ("attempts_month", 0), ("manual_fallbacks_month", 0), ("assisted_minutes", 3),
         ("hours_freed_month", 1), ("manual_capacity", 0), ("human_capacity", 0), ("machine_capacity", 0),
         ("required_slots", 0)], first)
    sensitivity = table(
        ["Сценарий", "Поток в мес.", "Предел в мес.", "Порог в мес.", "С трудом, ₽/договор",
         "Эффект, ₽", "ROI, %"],
        [("scenario", 0), ("volume", 0), ("capacity", 0), ("threshold", 0),
         ("full_unit_rub", 2), ("net_rub", 0), ("roi_pct", 1)], stress)
    value = table(
        ["Сценарий", "Вручную, ₽", "Труд после, ₽", "Проект, ₽", "Ценность времени, ₽",
         "Эффект, ₽", "Нужная доля времени, %", "Оба процесса справятся на пороге"],
        [("scenario", 0), ("manual_unit_rub", 2), ("labor_unit_rub", 2), ("project_unit_rub", 2),
         ("gain_unit_rub", 2), ("net_unit_rub", 2), ("min_realized_pct", 1),
         ("threshold_with_same_team", 0)], first)
    return f"""# Стоимость первичной проверки и границы расчёта

Прогноз по [сценарным допущениям](assumptions.json). Отсчёт начинается с единовременных вложений.
{guide} · [Все показатели в CSV](scenarios.csv)

![Полная стоимость первого года на одну операцию](cost.svg)

## Эффект относительно ручного процесса

{chart}

Порог показывает минимальный месячный объём для покрытия затрат за указанный период.
Стоимость с трудом включает работу сотрудника и все затраты проекта на договор.
В эффект входит только полезно использованная часть высвобожденного времени.
Окупаемость при постоянной нагрузке может выходить за горизонт таблицы.

## Ценность одного договора в первый год

{value}

Эффект на договор равен стоимости полезно использованного времени за вычетом затрат на проект.
Расчёт ведётся до округления. Доля свыше 100 % означает, что при этом объёме даже полное использование времени не покроет затраты за год.
Последний столбец проверяет, смогут ли при пороговой нагрузке одни и те же сотрудники справиться с работой каждым из двух способов.

## Пропускная способность

{capacity}

Последние четыре колонки показывают месячную производительность ручного процесса, предел сотрудников с сервисом, предел вычислений и минимальное число вычислительных узлов соответственно. Для ПК один узел соответствует одному рабочему компьютеру.

## Чувствительность за первый год

{sensitivity}

Если объём превышает предел, финансовый результат для всего потока не рассчитывается. Порог в такой строке носит теоретический характер. При неположительном ежемесячном эффекте срок окупаемости отсутствует.
"""


def chart(rows):
    points = [("Вручную", rows[0]["manual_unit_rub"], 0)] + [
        (r["scenario"], r["labor_unit_rub"], r["project_unit_rub"])
        for r in rows if r["feasible"]]
    step = max(100, ceil(max(a + b for _, a, b in points) / 100) * 100)
    scale = 520 / step
    items = ['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="420" viewBox="0 0 1000 420" role="img" aria-labelledby="name detail">',
             '<title id="name">Полная стоимость проверки одного договора в первом году</title>',
             '<desc id="detail">' + escape(". ".join(f"{n} — {fmt(a + b, 2)} ₽" for n, a, b in points)) + '</desc>',
             '<rect width="1000" height="420" rx="18" fill="#fff"/>',
             '<g font-family="Segoe UI, Arial, sans-serif" fill="#14233b" font-size="18">',
             '<text x="34" y="46" font-weight="700" font-size="26">Полная стоимость одной проверки в первый год</text>',
             '<text x="34" y="77" fill="#465772">Сценарный расчёт по разным объёмам работы, ₽ за договор</text>',
             '<rect x="34" y="101" width="20" height="16" rx="3" fill="#23467c"/>',
             '<text x="64" y="116">Работа сотрудника</text>',
             '<rect x="291" y="101" width="20" height="16" rx="3" fill="#40c2ad"/>',
             '<text x="321" y="116">Расходы на проект, включая внедрение</text>']
    for i, (name, labor, system) in enumerate(points):
        y = 150 + 56 * i
        x = 254
        head, tail = float(labor * scale), float(system * scale)
        items += [f'<text x="34" y="{y+22}">{escape(name)}</text>',
                  f'<rect x="{x}" y="{y}" width="{head:.2f}" height="30" fill="#23467c"/>',
                  f'<rect x="{x+head:.2f}" y="{y}" width="{tail:.2f}" height="30" fill="#40c2ad"/>',
                  f'<text x="964" y="{y+22}" text-anchor="end" font-weight="700">{fmt(labor+system,2)} ₽</text>']
    items.append('<text x="34" y="392" font-size="16" fill="#465772">Время сотрудника включает ожидание, проверку замечаний и решение.</text></g></svg>')
    return "\n".join(items) + "\n"


def artifacts(path=INPUTS, *, standalone=False):
    main, stress = cases(path)
    rows = [calculate(case, months) for months in (12, 36) for case in main.values()]
    trials = [calculate(case) for case in stress]
    stream = StringIO()
    writer = csv.writer(stream, delimiter=";", lineterminator="\n")
    writer.writerow(["section", *rows[0]])
    for tag, group in (("base", rows), ("sensitivity", trials)):
        for row in group:
            writer.writerow([tag, *(fmt(x, 6 if isinstance(x, Fraction) and x.denominator != 1 else 0,
                                         grouping=False) for x in row.values())])
    results = {"scenarios.csv": "\ufeff" + stream.getvalue(),
               "scenarios.md": markdown(rows, trials, standalone=standalone),
               "cost.svg": chart([row for row in rows if row["months"] == 12])}
    if standalone:
        results["assumptions.json"] = path.read_text(encoding="utf-8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, default=INPUTS)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Сверить опубликованные результаты")
    mode.add_argument("--out", type=Path, help="Сохранить в новом каталоге")
    args = parser.parse_args()
    outputs = artifacts(args.inputs, standalone=bool(args.out))
    if args.check:
        for name, content in outputs.items():
            if content != (HERE / name).read_text(encoding="utf-8"):
                raise SystemExit(f"Расчёт расходится с {name}.")
        print("Сверены таблицы, CSV и диаграмма затрат.")
    else:
        args.out.mkdir(parents=True, exist_ok=False)
        for name, content in outputs.items():
            (args.out / name).write_text(content, encoding="utf-8", newline="\n")
        print(f"Расчёт сохранён в {args.out}")

