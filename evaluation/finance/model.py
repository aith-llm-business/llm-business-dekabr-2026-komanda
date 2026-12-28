"""Сценарная оценка одной завершённой первичной проверки. Суммы в рублях."""

from dataclasses import dataclass, fields
from fractions import Fraction
from math import ceil, floor, isfinite


@dataclass(frozen=True)
class Scenario:
    label: str
    volume: int
    reviewers: int
    servers: int
    seconds_per_attempt: float
    retry_pct: float
    fallback_pct: float
    cost_per_attempt_rub: float
    application_setup_rub: float
    application_month_rub: float
    realized_pct: float
    manual_minutes: float
    success_minutes: float
    hourly_rub: float
    days: int
    hours_per_day: float
    reviewer_share_pct: float
    machine_share_pct: float
    peak_factor: float
    failed_attempt_minutes: float
    server_setup_rub: float
    server_month_rub: float
    unavailable: int = 0
    extra_seconds: float = 0

    def __post_init__(self):
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("Нужно название сценария.")
        for field in fields(self):
            if field.name == "label":
                continue
            value = getattr(self, field.name)
            if type(value) not in (int, float) or not isfinite(value) or value < 0:
                raise ValueError(field.name)
            if field.type is int and type(value) is not int:
                raise ValueError(field.name)
            if field.name.endswith("_pct") and value > 100:
                raise ValueError(field.name)
        if not (self.volume and self.days and self.hours_per_day and self.reviewers
                and self.manual_minutes and self.seconds_per_attempt):
            raise ValueError("Задайте положительные объём, время и число сотрудников.")
        if self.days > 31 or self.hours_per_day > 24 or self.peak_factor < 1:
            raise ValueError("Проверьте длительность работы и коэффициент пика.")
        if self.unavailable > self.servers:
            raise ValueError("Число недоступных узлов превышает число серверов.")
        if self.seconds_per_attempt > 60 * min(self.success_minutes, self.failed_attempt_minutes):
            raise ValueError("Первое ожидание должно помещаться в оба сценария.")


def calculate(case: Scenario, months: int = 12) -> dict:
    """Равномерный поток. После окончательной неудачи человек заканчивает работу вручную."""
    if type(months) is not int or months < 1:
        raise ValueError("Горизонт расчёта задаётся целыми месяцами.")
    # Десятичные значения переводим в дроби до расчётов, чтобы не сместить порог.
    p = {k: Fraction(str(v)) for k, v in vars(case).items() if k != "label"}
    volume = case.volume
    failed = p["fallback_pct"] / 100
    retry = p["retry_pct"] / 100
    duration = p["seconds_per_attempt"] + p["extra_seconds"]
    # Одно ожидание уже входит в оба исходных времени. Повтор добавляет только ожидание.
    minutes = ((1 - failed) * p["success_minutes"]
               + failed * (p["failed_attempt_minutes"] + p["manual_minutes"])
               + (p["extra_seconds"] + retry * duration) / 60)
    manual = p["manual_minutes"] * p["hourly_rub"] / 60
    labor = minutes * p["hourly_rub"] / 60
    # Если времени уходит больше, весь перерасход остаётся в расчёте.
    gain = min(manual - labor, (manual - labor) * p["realized_pct"] / 100)
    direct = p["cost_per_attempt_rub"] * (1 + retry)
    margin = gain - direct
    upfront = p["application_setup_rub"] + p["servers"] * p["server_setup_rub"]
    monthly = p["application_month_rub"] + p["servers"] * p["server_month_rub"]
    project = upfront + months * (monthly + volume * direct)
    benefit = volume * margin - monthly
    net = months * benefit - upfront
    threshold = max(1, ceil((upfront / months + monthly) / margin)) if margin > 0 else None

    # Серверная доля с запасом на пики. Сотрудники распределяют документы внутри месяца.
    hours = p["days"] * p["hours_per_day"]
    slots = max(1, case.servers) - case.unavailable
    slot_time = hours * 3600 * p["machine_share_pct"] / 100 / p["peak_factor"]
    capacity_machine = floor(slots * slot_time / (duration * (1 + retry)))
    reviewer_time = hours * 60 * p["reviewer_share_pct"] / 100
    capacity_human = case.reviewers * floor(reviewer_time / minutes)
    manual_capacity = case.reviewers * floor(reviewer_time / p["manual_minutes"])
    capacity = min(capacity_machine, capacity_human)
    feasible = volume <= capacity
    # Не приписываем экономию договорам, на которые у системы нет мощности.
    return {
        "scenario": case.label,
        "months": months,
        "volume": volume,
        "manual_unit_rub": manual,
        "manual_capacity": manual_capacity,
        "manual_feasible": volume <= manual_capacity,
        "assisted_minutes": minutes,
        "manual_fallbacks_month": volume * failed,
        "attempts_month": volume * (1 + retry),
        "labor_unit_rub": labor,
        "direct_unit_rub": direct,
        "fixed_month_rub": monthly,
        "upfront_rub": upfront,
        "required_slots": ceil(volume * (1 + retry) * duration / slot_time) if slot_time else None,
        "machine_capacity": capacity_machine,
        "human_capacity": capacity_human,
        "capacity": capacity,
        "feasible": feasible,
        "threshold": threshold,
        "threshold_reachable": threshold is not None and threshold <= capacity,
        "threshold_with_same_team": threshold is not None and threshold <= min(capacity, manual_capacity),
        "hours_freed_month": volume * (p["manual_minutes"] - minutes) / 60 if feasible else None,
        "recurring_unit_rub": labor + direct + monthly / volume if feasible else None,
        "project_total_rub": project if feasible else None,
        "project_unit_rub": project / (volume * months) if feasible else None,
        "full_unit_rub": labor + project / (volume * months) if feasible else None,
        "gain_unit_rub": gain if feasible else None,
        "net_unit_rub": net / (months * volume) if feasible else None,
        "net_rub": net if feasible else None,
        "roi_pct": 100 * net / project if feasible and project else None,
        "payback_months": upfront / benefit if feasible and benefit > 0 else None,
        "min_realized_pct": 100 * project / (months * volume * (manual - labor))
                            if feasible and manual > labor else None,
    }

