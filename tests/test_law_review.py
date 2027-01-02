"""Синтетические примеры. Проверяем обнаружение признака и его основание, а не исход спора."""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile
from datetime import date
import json

import pytest

from review import legal, server, assistant


@pytest.fixture
def client(tmp_path):
    app = server.create_app(tmp_path / "test.sqlite3")
    app.testing = True
    c = app.test_client()
    result = c.post("/api/auth/register", json={"name":"Тестовый сотрудник", "email":"law@example.test",
                                                "password":"Test-bundle-5490"})
    assert result.status_code == 201
    return c


def check(text,kind="unknown"):
    return legal.inspect(dict(contract=text,options=dict(kind=kind),policy=""))[0]


@pytest.mark.parametrize("key,text", [
    ("cancel","Заказчик не вправе отказаться от исполнения договора."),
    ("provider","Исполнитель вправе отказаться от договора без возмещения убытков заказчику."),
    ("limitation","Срок исковой давности сокращается до 2 месяцев."),
    ("intent","Сторона не несет ответственности за умышленное нарушение обязательств."),
    ("consumer","Потребитель подаёт иск исключительно по месту нахождения исполнителя."),
    ("privacy","Оператор поручает исполнителю обработку персональных данных."),
    ("secret","Любая информация является коммерческой тайной предприятия."),
    ("sign","Стороны используют простую электронную подпись."),
    ("labour","Исполнитель обязан соблюдать правила внутреннего трудового распорядка."),
    ("state","Основание закупки — 44-ФЗ."),
    ("procurement","Поставка по 223-ФЗ."),
    ("vat","В первичных документах НДС не выделяется отдельной строкой."),
    ("perform","Исполнитель оказывает услуги лично. Исполнитель вправе привлечь третьих лиц."),
])
def test_review_signals(key,text):
    contract="Договор возмездного оказания услуг\n2.1. "+text
    result=check(contract)
    item=next(f for f in result if f["code"]=="law_"+key)
    rule=legal._BASE["records"][key]
    assert item["quote"] in contract and item["source_quote"]==rule["quote"]
    assert item["kind"]=="clarify" and item["law_url"]==rule["url"]
    assert item["law_url"].startswith("https://www.consultant.ru/document/")


@pytest.mark.parametrize("text",[
    "Соглашение о неразглашении. Заказчик не вправе отказаться от исполнения договора.",
    "Договор безвозмездного оказания услуг. Заказчик не вправе отказаться от исполнения договора.",
    "Договор оказания услуг. Исполнитель вправе привлечь третьих лиц.",
    "Срок исковой давности не изменяется договором.",
    "Все споры рассматриваются исключительно по месту нахождения ответчика.",
    "Подрядчик не вправе отказаться от исполнения договора.",
    "Исполнитель обязан соблюдать технику безопасности.",
    "Оплата услуг производится после приёмки. Срок выплаты составляет 15 дней.",
])
def test_boundaries(text):
    assert not check(text)


def test_api_isolated_sources_and_exports(client,monkeypatch):
    data={"contract":"Договор об оказании услуг\n1.1. Заказчик не вправе отказаться от исполнения договора.",
          "options":{"kind":"services","side":"customer"}}
    def run(values):
        r=client.post("/api/reports",json={"mode":"rules","inputs":values})
        assert r.status_code==201, r.json
        return r.json
    result=run(data)
    assert result["inputs"]["deal"]["amount"] is None
    item=next(f for f in result["findings"] if f["code"]=="law_cancel")
    url="/api/reports/"+result["id"]
    assert client.get(url).json["law"]==result["law"]
    assert client.get(url+"/export/pdf").data.startswith(b"%PDF-")
    with ZipFile(BytesIO(client.get(url+"/export/docx").data)) as z:
        xml=z.read("word/document.xml").decode("utf-8")
        assert "None" not in xml and "Срок оплаты после подписания" not in xml
        assert item["law_url"] in xml and item["source"] in xml
    assert not run({**data,"options":{"legal":False}}).get("law")
    assert not any(f["code"]=="law_cancel" for f in run({**data,"options":{"kind":"other"}})["findings"])
    monkeypatch.setattr(assistant.llm,"available",lambda:True)
    monkeypatch.setattr(assistant.llm,"explain",lambda q,sources:dict(source=2,answer="Новая неверная статья 99999."))
    answer=client.post(url+"/questions",json={"question":"Есть ли правовые риски по статье 782?"}).json
    assert answer["method"]=="report" and "99999" not in str(answer) and "782" in str(answer)
    monkeypatch.setattr(assistant.llm,"explain",lambda q,sources:dict(source=2,answer=sources[1]["quote"]))
    assert assistant.answer(result,"Какие правовые риски?")["method"]=="local"


def test_update_boundaries(client,monkeypatch):
    assert client.get("/api/legal").json["admin"]
    raw=json.dumps(legal._BASE,ensure_ascii=False).encode()
    corrupt=deepcopy(legal._BASE)
    corrupt["records"]["cancel"]["url"]="https://example.invalid"
    with pytest.raises(ValueError):
        legal._validated(json.dumps(corrupt).encode())
    assert client.post("/api/legal/update",json={"url":"file:///bad"}).status_code==400
    monkeypatch.setattr(legal,"_remote",lambda: (_ for _ in ()).throw(ValueError()))
    assert client.post("/api/legal/update",json={}).status_code==502
    if date.today() >= date.fromisoformat(legal._BASE["edition"]):
        assert legal._validated(raw)==legal._BASE
        monkeypatch.setattr(legal,"_remote",lambda:legal._validated(raw))
        assert not client.post("/api/legal/update",json={}).json["changed"]


def test_partial_controls(client):
    for opts in ({"side":"consultant"},{"risks":1},{"kind":"wrong"},{"unsupported":True},
                 dict(contradictions=False,legal=False,risks=False,completeness=False)):
        response=client.post("/api/reports",json={"mode":"rules","inputs":{"contract":"Договор", "options":opts}})
        assert response.status_code==400
    res=client.post("/api/reports",json={"mode":"rules","inputs":{"contract":"Соглашение о неразглашении сторон."}})
    assert res.status_code==201 and res.json["inputs"]["template"]==""
    assert not any(f["code"] in ("payment","amount","acceptance","completeness_fee") for f in res.json["findings"])
