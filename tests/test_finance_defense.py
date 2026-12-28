"""Проверка расчёта на обеих сторонах порога и при перегрузке."""

from dataclasses import replace
from fractions import Fraction
from xml.etree import ElementTree

import pytest

from evaluation.finance.__main__ import HERE, artifacts, cases
from evaluation.finance.model import calculate

MAIN, _ = cases()
LOCAL, OFFICE, NETWORK = (MAIN[k] for k in ("local", "office", "network"))


def test_base_matches_local_estimate_and_wait_budget():
    r = calculate(LOCAL)
    assert r["manual_unit_rub"] == 375
    assert r["labor_unit_rub"] == 150
    assert r["project_total_rub"] == 200160
    assert r["full_unit_rub"] == 289
    assert r["net_rub"] == 123840
    assert r["hours_freed_month"] == 30
    assert r["roi_pct"] == Fraction(12384000, 200160)
    assert r["payback_months"] == Fraction(150000, 22820)
    assert r["threshold"] == 74
    assert calculate(replace(LOCAL, extra_seconds=344))["net_rub"] == 0
    assert calculate(replace(LOCAL, extra_seconds=60))["net_rub"] == 102240


@pytest.mark.parametrize("spec,year1,year3", [
    (LOCAL, 74, 37), (OFFICE, 2503, 1250), (NETWORK, 11442, 6568),
])
def test_threshold_does_not_depend_on_rounding(spec, year1, year3):
    for months, n in [(12, year1), (36, year3)]:
        row = calculate(spec, months)
        assert row["threshold"] == n and row["threshold_reachable"]
        assert calculate(replace(spec, volume=n - 1), months)["net_rub"] < 0
        assert calculate(replace(spec, volume=n), months)["net_rub"] >= 0


def test_server_capital_paid_once_and_charged_on_outage():
    r = calculate(OFFICE, 36)
    assert r["project_total_rub"] == 5540000 + 600000 + 36 * (40000 + Fraction(525, 1000) * 1500)
    assert r["net_rub"] == 1517650
    assert calculate(OFFICE)["net_rub"] == -2027450
    assert calculate(NETWORK)["net_rub"] == 5841750
    spare = calculate(replace(NETWORK, servers=4, unavailable=1))
    assert spare["net_rub"] == 5841750 - 3200000 - 12 * 65000
    assert spare["capacity"] == calculate(NETWORK)["capacity"] == 18102


def test_retry_and_full_manual_recovery_are_not_free():
    r = calculate(replace(LOCAL, retry_pct=10, fallback_pct=5))
    assert r["assisted_minutes"] == Fraction(1095, 100)
    assert r["direct_unit_rub"] == Fraction(165, 100)
    assert r["manual_fallbacks_month"] == 6 and r["attempts_month"] == 132
    assert r["net_rub"] == 103104
    stalled = calculate(replace(LOCAL, fallback_pct=100, realized_pct=0))
    assert stalled["assisted_minutes"] == 28 and stalled["gain_unit_rub"] == -45
    assert stalled["payback_months"] is None and stalled["threshold"] is None


def test_unused_time_reduces_effect_but_does_not_reduce_costs():
    r = calculate(replace(LOCAL, realized_pct=50))
    assert r["full_unit_rub"] == 289 and r["net_rub"] == -38160
    assert calculate(replace(LOCAL, volume=90, success_minutes=15))["net_rub"] == -37620
    assert calculate(replace(LOCAL, application_setup_rub=0, application_month_rub=0,
                             cost_per_attempt_rub=0))["roi_pct"] is None


def test_capacity_uses_slowest_stage_and_does_not_promise_full_savings():
    assert calculate(LOCAL)["capacity"] == 624
    assert calculate(OFFICE)["capacity"] == 3997
    for spec in (replace(NETWORK, unavailable=1), replace(NETWORK, extra_seconds=10)):
        r = calculate(spec)
        assert r["capacity"] == r["machine_capacity"] == 12068
        assert not r["feasible"] and r["net_rub"] is None and r["roi_pct"] is None
        assert r["payback_months"] is None and r["hours_freed_month"] is None
    blocked = calculate(replace(LOCAL, machine_share_pct=0))
    assert not blocked["threshold_reachable"] and blocked["required_slots"] is None


def test_office_manual_limit_and_incremental_cost_of_server():
    first = calculate(OFFICE)
    assert first["manual_feasible"] and first["manual_capacity"] == 1743
    assert first["threshold_reachable"] and not first["threshold_with_same_team"]
    assert calculate(OFFICE, 36)["threshold_with_same_team"]
    assert not calculate(replace(OFFICE, volume=first["threshold"]))["manual_feasible"]
    existing = calculate(replace(OFFICE, server_setup_rub=0))
    assert existing["net_rub"] == first["net_rub"] + 3200000
    assert existing["fixed_month_rub"] == first["fixed_month_rub"]
    assert existing["capacity"] == first["capacity"]


@pytest.mark.parametrize("spec", [LOCAL, OFFICE, NETWORK])
def test_unit_effect_includes_only_useful_time(spec):
    row = calculate(spec)
    assert row["net_unit_rub"] == row["gain_unit_rub"] - row["project_unit_rub"]
    assert row["net_unit_rub"] * spec.volume * 12 == row["net_rub"]
    assert (row["min_realized_pct"] > 100) == (spec == OFFICE)
    assert row["manual_feasible"]


@pytest.mark.parametrize("change", [
    {"volume": True}, {"reviewers": 1.5}, {"fallback_pct": 101}, {"retry_pct": -1},
    {"hourly_rub": float("nan")}, {"success_minutes": 0.1}, {"unavailable": 1}, {"peak_factor": 0.5}
])
def test_invalid_inputs(change):
    with pytest.raises(ValueError):
        replace(LOCAL, **change)


def test_published_results_match_source_and_diagram_is_valid():
    content = artifacts()
    assert ElementTree.fromstring(content["cost.svg"]).tag.endswith("svg")
    for name, result in content.items():
        assert (HERE / name).read_text(encoding="utf-8") == result


def test_standalone_report_includes_its_inputs_and_uses_local_links():
    files = artifacts(standalone=True)
    assert files["assumptions.json"] == (HERE / "assumptions.json").read_text(encoding="utf-8")
    assert "../../docs" not in files["scenarios.md"]
    assert files["scenarios.csv"] == artifacts()["scenarios.csv"]
