"""Вид замечания, его приоритет и решение сотрудника независимы."""
import json
from pathlib import Path
from secrets import token_urlsafe

import pytest
from werkzeug.exceptions import BadRequest

from evaluation.classification import evaluate
from review import classification, policies, scope
from review.retrieval import QUERIES
from review.server import _apply_decisions, _new_report, create_app


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("SVERKA_ENCODER", "off")


@pytest.fixture
def kit():
    return json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_bytes())


def replace(data, number, body):
    old = next(line for line in data["contract"].splitlines() if line.startswith(number + ". "))
    quote = number + ". " + body if body else ""
    data["contract"] = data["contract"].replace(old, quote)
    return quote


def test_known_in_every_format():
    metrics = evaluate.known()
    assert metrics["runs"] == metrics["exact"] == 30 * 8, metrics["differences"]
    assert metrics["expected"] == metrics["both"] == 32 * 8


def test_frozen_sample_reports_extras_separately():
    first, repeat = evaluate.fresh()
    assert (first["runs"], first["exact"], first["extra"], first["both"]) == (16, 5, 11, 16)
    assert repeat["found"] == repeat["expected"] == repeat["both"] == 18
    # Допускаем устранение последнего расхождения, но не новое или скрытое.
    assert repeat["differences"] in ([], [
        {"id": "fresh-12", "code": "payment", "expected": None,
         "actual": {"kind": "clarify", "risk": "high"}}
    ])


def test_scoring_cannot_hide_false_alarms_or_misses():
    label = {"kind": "missing", "risk": "medium"}
    expected = {"a": {"act": label}, "b": {"act": label}, "c": {}}
    actual = {"a": {}, "b": {"act": dict(label, risk="low")}, "c": {"act": label}}
    result = evaluate.score(expected, actual)
    assert result["missed"] == result["extra"] == result["found"] == result["kind"] == 1
    assert result["both"] == result["risk"] == result["exact"] == 0
    with pytest.raises(ValueError):
        evaluate.score(expected, {"a": {}})


@pytest.mark.parametrize("number,body,code,risk", [
    ("2.1", "Цена услуг указана в приложении № 1.", "amount", "high"),
    ("2.2", "Оплата производится в соответствии с приложением № 1.", "payment", "high"),
    ("2.2", "Срок оплаты стороны согласуют позднее.", "payment", "high"),
    ("3.1", "Срок приёмки установлен отдельным соглашением.", "acceptance", "medium"),
])
def test_reference_is_not_a_missing_clause(kit, number, body, code, risk):
    quote = replace(kit, number, body)
    item, = _new_report({"inputs": kit, "mode": "rules"})["findings"]
    assert (item["code"], item["kind"], item["risk"], item["quote"]) == (code, "clarify", risk, quote)
    replace(kit, number, "")
    assert evaluate.predict(kit) == {code: {"kind": "missing", "risk": risk}}


def test_due_date_is_not_a_reference_to_an_appendix(kit):
    quote = replace(kit, "2.2", "Заказчик оплачивает услуги не позднее 15 мая 2027 года.")
    item, = _new_report({"inputs": kit, "mode": "rules"})["findings"]
    assert (item["code"], item["kind"], item["quote"]) == ("payment", "clarify", quote)
    assert "дата" in item["reason"] and "документ" not in item["reason"]


@pytest.mark.parametrize("extra", ["", " Оплата производится в рублях."])
@pytest.mark.parametrize("body,kind", [
    ("Двусторонний акт приёмки услуг не применяется.", "deviation"),
    ("Стороны оформляют приёмку актом. Достаточно подписи Заказчика.", "deviation"),
    ("Стороны оформляют приёмку актом. Оформление акта не требуется.", "conflict"),
])
def test_payment_sentence_does_not_change_act(kit, extra, body, kind):
    replace(kit, "3.3", body + extra)
    assert evaluate.predict(kit) == {"act": {"kind": kind, "risk": "medium"}}


def test_every_rule_has_a_priority():
    codes = set(QUERIES) | scope.TOPICS.keys() | policies.TOPICS.keys() | policies.LIMITS.keys()
    assert codes == classification.RISK_BY_CODE.keys()
    for code in codes:
        for kind in classification.KIND_LABELS:
            item = classification.fields(code, kind)
            assert item["risk"] == classification.RISK_BY_CODE[code]
            assert classification.priority(item) in range(3)


def test_review_priorities_and_team_rules(kit):
    replace(kit, "2.3", "")
    replace(kit, "3.3", "")
    kit["policy"] += "\n4.1. Обязательно включить условие о разрешении споров."
    report = _new_report({"inputs": kit, "mode": "rules"})
    assert [(i["code"], i["kind"], i["risk"]) for i in report["findings"]] == [
        ("price_change", "missing", "high"), ("act", "missing", "medium"), ("dispute", "missing", "low")
    ]
    settings = {"revision": 1, "limits": {"max_price": 400000}, "required": ["force"]}
    _, items = policies.check(kit, settings)
    assert [(i["code"], i["kind"], i["risk"]) for i in items] == [
        ("rule_max_price", "deviation", "high"), ("rule_force", "missing", "low")
    ]


def test_policy_does_not_duplicate_a_missing_clause(kit, tmp_path):
    replace(kit, "3.3", "")
    app = create_app(tmp_path / "classification.sqlite3")
    app.config["TESTING"] = True
    client = app.test_client()
    registration = {"name": "Проверка", "email": "qa@example.test", "password": token_urlsafe(16)}
    assert client.post("/api/auth/register", json=registration).status_code == 201
    settings = dict(revision=0, enabled=True, effective=policies.today(),
                    limits={"max_price": 400000}, required=["act", "force"])
    assert client.post("/api/policies", json=settings).status_code == 201
    result = client.post("/api/reports", json={"inputs": kit, "mode": "rules"})
    assert result.status_code == 201
    report = result.json
    assert [f["code"] for f in report["findings"]] == ["rule_max_price", "act", "rule_force"]
    check, = [c for c in report["coverage"] if c["code"] == "rule_act"]
    assert check["related"] == "act"
    assert client.get("/api/reports/" + report["id"]).json == report


def test_reviewer_cannot_override_classification(kit):
    replace(kit, "2.3", "")
    report = _new_report({"inputs": kit, "mode": "rules"})
    change = {"code": "price_change", "status": "accepted", "note": "", "edited_suggestion": ""}
    for field in ("risk", "kind", "severity"):
        with pytest.raises(BadRequest):
            _apply_decisions(report, dict(revision=1, decision="pending", comment="",
                                          findings=[{**change, field: "low"}]))
    _apply_decisions(report, dict(revision=1, decision="pending", comment="", findings=[change]))
    finding, = report["findings"]
    assert (finding["kind"], finding["risk"], finding["status"]) == ("missing", "high", "accepted")
