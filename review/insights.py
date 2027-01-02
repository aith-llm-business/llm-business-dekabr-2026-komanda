"""Аналитика по сохранённым проверкам и ручная проверка обратной связи."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
from statistics import median

from flask import abort, jsonify, request

from . import accounts, classification, policies, scope, risks, legal
from .validation import _object


REASONS = {
    "false_positive": "Ложное срабатывание",
    "wrong_risk": "Неверный уровень риска",
    "misread": "Неверное толкование условия",
    "exception": "Согласованное исключение",
    "wrong_edit": "Некорректная правка",
    "other": "Другая причина",
}
TOPICS = {
    **risks.TITLES, **legal.TITLES,
    **scope.CORE, **{key: value[0] for key, value in scope.TOPICS.items()},
    **{key: value[0] for key, value in policies.LIMITS.items()},
}
ACTIONS = {
    "no_issue": "Не выдавать замечание при выполненном требовании",
    "review": "Запросить уточнение вместо однозначного вывода",
    "source": "Пересмотреть основание с учётом контекста пункта",
    "edit": "Сохранить замечание и пересмотреть предложенную правку",
    "exception": "Проверить срок и область действия согласованного исключения",
    **classification.RISK_LABELS,
}
OUTCOMES = {
    "false_positive": ("no_issue", "review"),
    "wrong_risk": ("high", "medium", "low"),
    "misread": ("source", "no_issue", "review"),
    "exception": ("exception",),
    "wrong_edit": ("edit",),
    "other": tuple(ACTIONS),
    "unclassified": tuple(ACTIONS),
}


def validate_change(change):
    fields = {"code", "status", "note", "edited_suggestion"}
    if isinstance(change, dict) and "feedback" in change:
        fields.add("feedback")
        reason = change["feedback"]
        if change.get("status") != "dismissed" or not isinstance(reason, str) or reason not in REASONS:
            abort(400, "Выберите категорию для отклонённого замечания.")
    _object(change, fields)


def apply_feedback(original, change):
    # Старые клиенты не посылают категорию при сохранении других полей.
    if change["status"] != "dismissed":
        original.pop("feedback", None)
    elif "feedback" in change:
        original["feedback"] = change["feedback"]


def _now():
    return datetime.now(timezone.utc)


def mark_decision(report):
    """Отметка только при смене решения, без подмены времени при правке комментария."""
    if report["decision"] == "pending":
        report.pop("decided_at", None)
    else:
        report["decided_at"] = _now().isoformat()


def _instant(value):
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else None
    except (ValueError, TypeError):
        return None


def _measure(values, start, end):
    if start and end and end >= start:
        values.append((end - start).total_seconds() * 1000)


def _summary(values):
    if not values:
        return dict(n=0, mean=None, p50=None, p95=None)
    values = sorted(values)
    return dict(n=len(values), mean=round(sum(values) / len(values), 2),
                p50=round(median(values), 2), p95=round(values[math.ceil(.95 * len(values)) - 1], 2))


def _reason(item):
    return item.get("feedback") if item.get("feedback") in REASONS else "unclassified"


def _topic(code):
    return TOPICS.get(code.removeprefix("rule_"), "Другая тема")


def _options(item):
    risk = classification.risk_of(item)
    return {key: ACTIONS[key] for key in OUTCOMES[_reason(item)] if key != risk}


def _counts(counter):
    return [{"label": name, "count": n} for name, n in counter.most_common()]


def _stage_stats(db, where, args, now):
    # Маршрут последовательный. Вход во второй и последующие этапы совпадает
    # с завершением предыдущего. Имена сотрудников и названия этапов не выбираем.
    rows = db.execute("""
        SELECT a.id, a.started_at, s.position, s.status, s.completed_at, s.due_on
        FROM reports r JOIN approval_routes a ON a.report_id=r.id
        JOIN approval_stages s ON s.route_id=a.id
    """ + where + " ORDER BY a.id, s.position", args)
    stages = defaultdict(lambda: dict(active=0, overdue=0, approved=0, returned=0, times=[], waits=[]))
    route_id, start = None, None
    today = now.astimezone().date().isoformat()
    for row in rows:
        if row["id"] != route_id:
            route_id, start = row["id"], _instant(row["started_at"])
        state = row["status"]
        if state in ("cancelled", "waiting"):
            continue
        stats = stages[row["position"] + 1]
        stats[state] += 1
        if state == "active":
            _measure(stats["waits"], start, now)
            if row["due_on"] and row["due_on"] < today:
                stats["overdue"] += 1
        else:
            end = _instant(row["completed_at"])
            _measure(stats["times"], start, end)
            start = end
    result = []
    for position, stage in sorted(stages.items()):
        durations = _summary(stage.pop("times"))
        waiting = max(stage.pop("waits"), default=None)
        result.append(dict(stage, position=position, duration=durations, longest_open=waiting))
    return result


def _analytics(db, user, team, days, now):
    where = " WHERE r.owner_id IS NOT NULL" if team else " WHERE r.owner_id=:owner"
    args = {"owner": user["id"]}
    if days:
        where += " AND r.created_at >= :since"
        args["since"] = (now - timedelta(days=days)).isoformat()
    # Одна строка на сохранённую версию. JOIN с этапами дал бы повторные подсчёты.
    rows = db.execute("""
        SELECT r.id,r.revision,r.created_at,r.decision,r.mode,r.snapshot,
               EXISTS(SELECT 1 FROM reports child WHERE child.parent_id=r.id) AS superseded,
               a.status AS route,a.started_at,a.completed_at
        FROM reports r LEFT JOIN approval_routes a ON a.report_id=r.id
    """ + where + " ORDER BY r.created_at DESC, r.id", args)
    cases = Counter(pending=0, forward=0, returned=0, superseded=0)
    statuses = Counter(accepted=0, dismissed=0, pending=0)
    routes = Counter(approved=0, returned=0, active=0, cancelled=0)
    modes, topics, reasons = Counter(), Counter(), Counter()
    sources = Counter(single=0, partial=0, full=0, legal=0)
    automatic = Counter(total=0, local=0, changed=0, blocked=0, fallback=0, rules=0)
    durations, decisions, approvals, candidates = [], [], [], []
    mode_times = defaultdict(list)
    for row in rows:
        report = json.loads(row["snapshot"])
        inputs = report.get("inputs", {})
        supplied = (inputs.get("template"), inputs.get("policy"),
                    *((inputs.get("deal") or {}).get(k) for k in ("amount", "payment_days", "acceptance_days")))
        sources["full" if all(supplied) else "partial" if any(supplied) else "single"] += 1
        sources["legal"] += int(bool(report.get("law")))
        state = row["decision"]
        if state == "pending" and row["superseded"]:
            state = "superseded"
        cases["returned" if state == "return" else state] += 1
        mode = row["mode"] if row["mode"] in ("rules", "llm", "disputa", "auto", "fallback") else "other"
        modes[mode] += 1
        auto = report.get("automatic", {})
        if auto.get("route") in ("rules", "blocked", "fallback", "local"):
            automatic["total"] += 1
            automatic[auto["route"]] += 1
            if auto["route"] == "local" and auto.get("changed"):
                automatic["changed"] += 1
        duration = report.get("duration_ms")
        if type(duration) in (float, int) and 0 <= duration < 1e15:
            durations.append(duration)
            mode_times[mode].append(duration)
        route = row["route"]
        if route:
            routes[route] += 1
        if state in ("forward", "return"):
            if route in ("approved", "returned"):
                end = _instant(row["completed_at"])
                _measure(approvals, _instant(row["started_at"]), end)
            else:
                end = _instant(report.get("decided_at"))
            _measure(decisions, _instant(row["created_at"]), end)
        for item in report.get("findings", ()):
            status = item.get("status", "pending")
            statuses[status] += 1
            topic = _topic(item["code"])
            topics[topic] += 1
            if status != "dismissed":
                continue
            reason = _reason(item)
            reasons[REASONS.get(reason, "Без категории")] += 1
            # Только владелец видит ссылки на свои записи. Общая сводка
            # не содержит идентификаторов, цитат, заголовков и комментариев.
            if not team:
                candidates.append(dict(report_id=row["id"], revision=row["revision"], code=item["code"],
                                       topic=topic, reason=reason, created_at=row["created_at"]))
    return dict(team=team, days=days, as_of=now.isoformat(), count=sum(cases.values()),
                sources=sources, cases=cases, findings=statuses, routes=routes, automatic=automatic, topics=_counts(topics),
                reasons=_counts(reasons), candidates=candidates,
                calculation=_summary(durations), decision=_summary(decisions),
                approval=_summary(approvals), stages=_stage_stats(db, where, args, now),
                modes=[dict(mode=key, count=n, duration=_summary(mode_times[key]))
                       for key, n in modes.most_common()])


def _candidate(db, user, payload):
    if (type(payload["revision"]) is not int or
            not all(isinstance(payload[k], str) for k in ("report_id", "code"))):
        abort(400, "Укажите проверку и замечание.")
    row = db.execute("SELECT revision, snapshot FROM reports WHERE id=? AND owner_id=?",
                     (payload["report_id"], user["id"])).fetchone()
    if not row:
        abort(404, "Проверка не найдена.")
    if row["revision"] != payload["revision"]:
        abort(409, "Проверка обновилась. Обновите сводку и заново сверьте замечание.")
    for item in json.loads(row["snapshot"])["findings"]:
        if item["code"] == payload["code"] and item["status"] == "dismissed":
            return item
    abort(409, "Замечание отсутствует или уже пересмотрено.")


def _example(item, outcome):
    # Конструируем заново исключительно по словарю. Удаление имён регулярными
    # выражениями не гарантировало бы, что в JSON не попадёт фрагмент договора.
    return {
        "тема": _topic(item["code"]),
        "тип": classification.KIND_LABELS.get(classification.kind_of(item), "Не указан"),
        "риск": classification.RISK_LABELS.get(classification.risk_of(item), "Не указан"),
        "причина": REASONS.get(_reason(item), "Без категории"),
        "ожидаемое_поведение": _options(item)[outcome],
    }


def install(app, store):
    @app.get("/api/insights")
    def insights():
        days, area = request.args.get("days", "30"), request.args.get("scope", "mine")
        if days not in ("7", "30", "90", "all") or area not in ("mine", "team"):
            abort(400, "Проверьте период и область анализа.")
        with store.connect() as db:
            user = accounts.require_user(db)
            if area == "team" and user["role"] != "admin":
                abort(403, "Общая сводка доступна администратору.")
            return jsonify(_analytics(db, user, area == "team", 0 if days == "all" else int(days), _now()))

    @app.post("/api/insights/review")
    def review_feedback():
        payload = _object(request.get_json(), {"report_id", "code", "revision"})
        with store.connect() as db:
            item = _candidate(db, accounts.require_user(db), payload)
            return jsonify(options=_options(item), note=item["note"], reason=item["reason"],
                           quote=item["quote"], source=item["source"], source_quote=item["source_quote"])

    @app.post("/api/insights/example")
    def export_feedback():
        payload = _object(request.get_json(), {"report_id", "code", "revision", "confirmed", "outcome"})
        if payload["confirmed"] is not True:
            abort(400, "Сначала сверьте замечание с его основанием.")
        with store.connect(write=True) as db:
            user = accounts.require_user(db)
            item = _candidate(db, user, payload)
            outcome = payload["outcome"]
            if not isinstance(outcome, str) or outcome not in _options(item):
                abort(400, "Выберите ожидаемое поведение.")
            result = _example(item, outcome)
            accounts.record(db, user["id"], "Подготовлен обезличенный пример замечания", payload["report_id"])
            return jsonify(result)
