from collections import Counter
import csv
from io import StringIO
import json

import pytest

from evaluation import pilot


def _cases():
    return [
        {"id": f"T{index:02}", "expected": {"act": {"kind":"deviation"}},
         "data": dict(title="Договор", contract="Договор", template="Шаблон",
                      policy="Регламент", deal={})}
        for index in range(1, 13)
    ]


def _stream(rows):
    stream = StringIO()
    writer = csv.DictWriter(stream, pilot.FIELDS, delimiter=";")
    writer.writeheader()
    writer.writerows(rows)
    stream.seek(0)
    return stream


def test_schedule_is_balanced_and_hides_labels(tmp_path):
    destination = tmp_path / "pilot"
    pilot.schedule(_cases(), destination)
    for person in pilot.PEOPLE:
        tasks = json.loads((destination / (person + ".json")).read_text(encoding="utf-8"))
        assert len({row["договор"] for row in tasks}) == 12
        assert Counter(row["способ"] for row in tasks) == {mode:4 for mode in pilot.MODES}
        assert Counter(row["способ"] for row in tasks[:6]) == {mode:2 for mode in pilot.MODES}
        assert [row["порядок"] for row in tasks] == list(range(1, 13))
        assert not any("expected" in row or "expected" in row["входы"] for row in tasks)

    with (destination / "журнал.csv").open(encoding="utf-8-sig", newline="") as stream:
        missing = pilot.summarize(stream, 900)
    assert missing["planned_contracts_with_all_three_modes"] == 12
    assert missing["unmeasured_protocol_rows"] == 36
    assert missing["methods"]["вручную"]["cost_rub_per_completion"] is None
    with pytest.raises(FileExistsError):
        pilot.schedule(_cases(), destination)


def _entry(person, case, mode, seconds, *, order=1, missed=0, critical=0, false=0,
           state="готово", cost="0", wait=0):
    entry = dict(zip(pilot.PREFIX, (person, case, mode, order)))
    entry.update({
        "начало_мск": "2026-12-27T14:00:00+03:00",
        "решение_мск": f"2026-12-27T14:{seconds//60:02}:{seconds%60:02}+03:00",
        "ожидание_модели_сек": wait, "число_повторов": 0, "стоимость_руб": cost,
        "состояние": state, "пояснение": "" if state == "готово" else "Тестовый сбой",
    })
    if state != "не завершено":
        entry.update(dict(zip(pilot.QUALITY, (2, missed, critical, false, 1))))
        entry["решение"] = "Доработка"
    return entry


def test_summary_counts_failed_attempt_cost_and_completed_pairs():
    rows = [
        _entry("У1", "T01", "вручную", 600, missed=1, critical=1),
        _entry("У2", "T01", "правила", 360, false=1),
        _entry("У3", "T01", "гибрид", 300, wait=30, cost="2,50"),
        _entry("У2", "T02", "гибрид", 120, order=2, wait=15, cost="3", state="не завершено"),
        _entry("У1", "T02", "правила", 540, order=2, false=1, state="готово после ручной проверки"),
        {"участник":"У3", "договор":"T02", "способ":"вручную", "порядок":2},
    ]
    report = pilot.summarize(_stream(rows), 900)
    assert report["unmeasured_protocol_rows"] == 1
    assert report["completed_contracts_with_all_three_modes"] == 1
    assert report["difference_from_manual_on_completed_pairs"]["гибрид"]["median_saved_seconds"] == 300
    hybrid = report["methods"]["гибрид"]
    assert hybrid["completed"] == hybrid["unfinished"] == 1
    assert hybrid["median_seconds"] == 210 and hybrid["p95_seconds"] == 300
    assert hybrid["cost_rub_per_completion"] == 110.50
    assert hybrid["recall"] == 1
    assert report["methods"]["вручную"]["critical_missed"] == 1
    assert report["methods"]["правила"]["fallback"] == 1


@pytest.mark.parametrize("change, message", [
    ({"ожидание_модели_сек": 1}, "Ожидание"),
    ({"длительность_сек": 1}, "Длительность"),
    ({"решение_мск": "2026-12-27T14:30:00+05:00"}, "смещением"),
    ({"критические_пропуски": 1}, "пропусков"),
])
def test_bad_inputs_are_reported_with_line_number(change, message):
    row = _entry("У1", "T01", "вручную", 60)
    with pytest.raises(ValueError, match="Строка 2.*" + message):
        pilot.summarize(_stream([dict(row, **change)]), 900)


def test_same_person_does_not_repeat_case():
    rows = [_entry("У1", "T01", "вручную", 60), _entry("У1", "T01", "правила", 60, order=2)]
    with pytest.raises(ValueError, match="Повторился договор"):
        pilot.summarize(_stream(rows), 900)
