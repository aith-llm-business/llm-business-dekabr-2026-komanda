"""Воспроизведение оценок на синтетических данных. Веса и сеть не нужны."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from evaluation.audit import verify_run, verify_trial
from evaluation.run import ENGINE, HERE, engine_hash, read_cases


def test_independent_inputs_are_distinct_and_balanced():
    cases = read_cases(HERE / "fresh-v21.json")
    assert len(cases) == 16 and {item["split"] for item in cases} == {"test"}
    assert sum(not row["expected"] for row in cases) == 4
    from evaluation.metrics import CODES
    assert all(sum(code in row["expected"] for row in cases) == 4 for code in CODES)
    contracts = {c["data"]["contract"] for c in cases}
    prior = {c["data"]["contract"] for group in ("golden", "challenge", "holdout", "blind-v2")
             for c in read_cases(HERE / (group + ".json"))}
    assert len(contracts) == len(cases) and contracts.isdisjoint(prior)


def test_control_inputs_frozen_before_run():
    assert sha256((HERE / "fresh-v21.json").read_bytes()).hexdigest() == (
        "7fe2a3e22d1be6a7d28b5d87be23f0d186fecf08ee28f60be1141d8eadd26834"
    )


def test_recheck_keeps_first_measurement():
    before = HERE / "v2/blind-v2-results.json"
    after = HERE / "v231/blind-v2-results.json"
    verify_run("blind-v2", before, HERE / "v2/engine.py.txt")
    verify_run("blind-v2", after, ENGINE)
    a, b = [json.loads(p.read_bytes()) for p in (before, after)]
    assert a["engine_sha256"] != b["engine_sha256"] == engine_hash()
    for key in ("dataset_sha256", "adapter_sha256", "weight_sha256"):
        assert a[key] == b[key]
    assert a["methods"][-1]["test"]["fp"] == 20
    assert b["methods"][-1]["test"]["fp"] == b["methods"][-1]["test"]["fn"] == 0


def test_trial_checks_semantic_pointers_and_counts():
    data = json.loads((HERE / "v2/models/qwen3.5-4b-6t-16.json").read_bytes())
    verify_trial(data)
    for key, value in [("complete", False), ("correct", 96), ("total", 101), ("peak_kib", 1)]:
        with pytest.raises(ValueError):
            verify_trial(dict(data, **{key: value}))
    copy = deepcopy(data)
    copy["cases"][0]["hints"]["amount"] = "2.1. Чужой фрагмент."
    with pytest.raises(ValueError, match="отсутствует"):
        verify_trial(copy)


def test_api_serves_measured_results_only(tmp_path):
    from review.server import create_app
    client = create_app(tmp_path / "metrics.sqlite3").test_client()
    assert client.get("/api/evaluation/models").status_code == 401
    assert client.post("/api/auth/register", json={
        "name": "Участник", "email": "metrics@example.test", "password": "Synthetic-1234"
    }).status_code == 201
    assert client.get("/api/evaluation?set=blind-v2").get_json()["total"] == 24
    new = client.get("/api/evaluation?set=fresh-v21").get_json()
    assert new["total"] == 16 and new["engine_sha256"] != engine_hash()
    archived = client.get("/api/evaluation?set=final-v22").get_json()
    assert archived["total"] == 24 and archived["engine_sha256"] != engine_hash()
    latest = client.get("/api/evaluation?set=independent-v23").get_json()
    assert latest["total"] == 20 and latest["engine_sha256"] != engine_hash()
    rechecks = client.get("/api/evaluation/rechecks").get_json()
    assert [r["name"] for r in rechecks] == ["blind-v2", "fresh-v21", "final-v22", "independent-v23"]
    assert rechecks[0]["first"] == 0.75 and rechecks[0]["typed"] == 24
    assert rechecks[1]["exact"] == 16 and rechecks[1]["typed"] == 13
    assert rechecks[2]["first"] < rechecks[2]["latest"] and rechecks[2]["exact"] == 24
    assert rechecks[3]["first"] < rechecks[3]["latest"]
    result = client.get("/api/evaluation/models").get_json()
    assert {m["name"] for m in result} >= {"qwen3-1.7b", "qwen3.5-4b"}
    assert all(m["count"] * 6 == m["total"] for m in result)
    assert all("cases" not in m for m in result)


def test_v23_freeze_and_fresh_runs():
    dataset = HERE / "independent-v23.json"
    assert sha256(dataset.read_bytes()).hexdigest() == "52d32390bc6d8832a719b34a3393a60f701899d4467eacd80e39235500149186"
    cases = read_cases(dataset)
    assert len(cases) == 20 and sum(not row["expected"] for row in cases) == 6
    assert sum(len(c["expected"]) for c in cases) == 34
    prior = {c["data"]["contract"] for name in ("golden","challenge","holdout","blind-v2","fresh-v21","final-v22")
             for c in read_cases(HERE / (name + ".json"))}
    current = {c["data"]["contract"] for c in cases}
    assert len(current) == 20 and current.isdisjoint(prior)
    path = HERE / "v23/independent-v23-results.json"
    verify_run("independent-v23", path, HERE / "v23/engine.py.txt")
    verify_run("independent-v23", HERE / "v231/independent-v23-results.json", ENGINE)
    report = json.loads(path.read_bytes())
    assert all(not row.get("reused") for row in report["methods"][-1]["cases"])
