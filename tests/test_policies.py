"""Пользовательские требования и редакции. Только вымышленные материалы и временная БД."""
from secrets import token_urlsafe

import pytest

from review import policies, server


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(policies, "today", lambda: "2027-01-10")
    app = server.create_app(tmp_path/"rules.sqlite3")
    app.config["TESTING"] = True
    return app


def register(app, name):
    client = app.test_client()
    result = client.post("/api/auth/register", json={
        "name": name, "email": f"{name}@example.test", "password": token_urlsafe(16),
    })
    assert result.status_code == 201
    return client


def cfg(revision=0, **changes):
    return {"revision":revision, "enabled":True, "effective":"2027-01-10",
            "limits":{"max_price":1000}, "required":["force"], **changes}


def submit(owner, data):
    response = owner.post("/api/reports", json={"inputs":data, "mode":"rules"})
    assert response.status_code == 201, response.json
    return response.json


def test_private_rules_apply_only_to_new_reports(app, monkeypatch):
    guest = app.test_client()
    assert guest.get("/api/policies").status_code == 401
    assert guest.post("/api/policies",json=cfg()).status_code == 401
    admin, owner = register(app, "admin"), register(app, "owner")
    material = owner.get("/api/examples").json[0]
    before = submit(owner, material)
    first = owner.post("/api/policies",json=cfg())
    assert first.status_code == 201
    assert first.json["versions"][0]["state"]=="active"
    assert owner.post("/api/policies",json=cfg()).status_code == 409
    assert admin.get("/api/policies").json["versions"] == []
    assert "policy_version" not in submit(admin,material)
    current = submit(owner, material)
    by_code = {f["code"]:f for f in current["findings"]}
    assert len(by_code) == len(current["findings"])
    assert by_code["rule_max_price"]["status"]=="pending"
    assert by_code["rule_max_price"]["quote"] in material["contract"]
    assert by_code["rule_max_price"]["severity"]=="medium"
    assert by_code["rule_force"]["severity"]=="clarify"
    assert by_code["rule_force"]["quote"]==""
    assert "редакция 1" in by_code["rule_force"]["source"]
    assert current["policy_version"]["revision"]==1
    assert owner.get("/api/reports/"+before["id"]).json==before
    assert admin.get("/api/reports/"+current["id"]).status_code==404
    response = owner.post("/api/policies",json=cfg(1,enabled=False,effective="2027-02-01"))
    assert [v["state"] for v in response.json["versions"]]==["planned","active"]
    assert submit(owner,material)["policy_version"]["revision"]==1
    monkeypatch.setattr(policies,"today",lambda:"2027-02-01")
    later = submit(owner,material)
    assert later["policy_version"]["revision"]==2
    assert not any(f["code"].startswith("rule_") for f in later["findings"])
    assert owner.get("/api/reports/"+current["id"]).json==current


def test_reject_invalid_settings(app):
    c = register(app,"quality")
    for changes in (
        {"enabled":1}, {"limits":{"max_price":True}}, {"required":["act","act"]}, {"required":[{}]},
        {"required":["anything"]}, {"limits":{"min_payment":0}}, {"limits":{"max_advance":101}},
        {"limits":{"min_payment":6,"max_payment":5}}, {"limits":{"max_advance":-1}},
        {"limits":{}, "required":[]}, {"effective":"2027-02-30"}, {"revision":False},
        {"effective":"2027-01-09"}, {"owner_id":"no"}, {"limits":{"max_price":0}},
    ):
        assert c.post("/api/policies",json=cfg(**changes)).status_code==400,changes
    assert c.get("/api/policies").json["versions"]==[]


def test_editions_isolated_and_source_traced(app,monkeypatch):
    a,b = register(app,"admin"),register(app,"worker")
    data = b.get("/api/examples").json[0]
    assert b.post("/api/library",json={"kind":"policy","title":"Порядок","text":data["policy"]}).status_code==201
    initial = b.get("/api/library").json[0]
    url = f"/api/library/{initial['id']}/editions"
    new = {"title":"Порядок II", "text":"Уточнить сроки в приложении.", "revision":1, "effective":"2027-01-15"}
    assert a.get(url).status_code==404
    assert a.post(url,json=new).status_code==404
    assert b.post(url,json={**new,"text":"\0"}).status_code==400
    assert b.post(url,json=new).status_code==201
    assert b.delete("/api/library/"+initial["id"]+"?revision=1").status_code==409
    assert b.post(url,json=new).status_code==409
    assert b.get("/api/library").json==[initial]
    assert [r["state"] for r in b.get(url).json]==["planned","active"]
    assert b.get("/api/library?editions=1").json[0]["scheduled"]=="2027-01-15"
    assert "актуальность" not in submit(b,data)["warning"]
    monkeypatch.setattr(policies,"today",lambda:"2027-01-15")
    assert b.get("/api/library").json[0]["title"]==new["title"]
    assert [r["state"] for r in b.get(url).json]==["active","archived"]
    stale = submit(b,data)
    assert "регламент" in stale["warning"]
    assert "регламент" not in submit(a,data)["warning"]
    assert b.delete("/api/library/"+initial["id"]).status_code==200
    assert b.get(url).status_code==404
    assert b.get("/api/reports/"+stale["id"]).json==stale


def test_pending_first_edition_and_replacement(app,monkeypatch):
    c = register(app,"desk")
    result = c.post("/api/library?editions=1",
        json={"kind":"template","title":"Практика","text":"Аванс отсутствует.","effective":"2027-03-15"})
    assert result.status_code == 201
    assert result.json[0]["active"] is None
    assert c.get("/api/library").json==[]
    url=f"/api/library/{result.json[0]['id']}/editions"
    proposal={"title":"Форма","text":"Если договор требует согласования.","revision":1}
    assert c.post(url,json={**proposal,"effective":"2027-03-16"}).status_code==409
    assert c.post(url,json={**proposal,"effective":"2027-03-14"}).status_code==201
    monkeypatch.setattr(policies,"today",lambda:"2027-03-16")
    assert c.get("/api/library").json[0]["title"]=="Форма"


@pytest.mark.parametrize("text,setting,limit,result",[
    ("1. Заказчик перечисляет предоплату 30%.","max_advance",30,None),
    ("1. Предоплата составляет 40,5 % суммы.","max_advance",40,"medium"),
    ("2. Заказчик перечисляет 15 % авансом.","max_advance",0,"medium"),
    ("2. Без аванса.","max_advance",0,None),
    ("2. Аванс от 5 до 15%.","max_advance",10,"clarify"),
    ("2. Аванс 20%, остаток 80%.","max_advance",30,"clarify"),
    ("3. Оплата в течение 12 календарных дней после подписания акта.","min_payment",15,"medium"),
    ("3. Оплата в течение 10 рабочих дней.","max_payment",15,"clarify"),
    ("3. Срок приёмки составляет 12 календарных дней.","max_acceptance",10,"medium"),
    ("1. Общая стоимость услуг составляет 12 500 рублей.","max_price",12_500,None),
    ("1. Общая стоимость услуг составляет 12 500 рублей.","max_price",10_000,"medium"),
    ("1. Общая стоимость услуг составляет 12 500 рублей.\n2. Стоимость услуг 14 000 рублей.","max_price",5000,"clarify"),
])
def test_limits(text,setting,limit,result):
    coverage, findings = policies.check({"contract":text},cfg(1,limits={setting:limit},required=[]))
    assert coverage[0]["code"]=="rule_"+setting
    if not result:
        assert not findings
        return
    assert len(findings)==1
    item=findings[0]
    assert item["severity"]==result
    assert item["source_quote"]==coverage[0]["requirement"]
    assert item["quote"] in text


def test_required_mention_is_not_verdict():
    checks, findings = policies.check({"contract":"1. Акт приёмки составляют в двух экземплярах.\n2. Неустойка составляет 1%."},
                                      cfg(1,limits={},required=["act","penalty","dispute"]))
    assert all(c["scope"]=="topic" for c in checks)
    assert [f["code"] for f in findings]==["rule_dispute"]
