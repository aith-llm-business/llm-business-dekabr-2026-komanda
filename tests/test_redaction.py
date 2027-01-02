from copy import deepcopy
from secrets import token_urlsafe

import pytest

from review import server

INPUTS = {
    "title": "Сделка с Анной Примеровой",
    "contract": (
        "1.1. Стоимость 89 123 456 789 рублей. Оплата — 30 дней.\n"
        "Анна Примерова, demo@example.test, +7 (901) 123-45-67\n"
        "Паспорт РФ: серия 00 01, номер 123456. СНИЛС 123-456-789 01.\n"
        "ИНН 000000000001, КПП 000000002, ОГРНИП 000000000000003, "
        "БИК 000000004, р/с № 00000000000000000005, к/с 00000000000000000006."
    ),
    "template": "Тел.: 89011234567, DEMO@example.test, Анна Примерова.",
    "policy": "Для сделки с Анной\nПримеровой срок 30 дней. СНИЛС: 12345678901.",
    "deal": {"amount": 89123456789, "payment_days": 30, "acceptance_days": 5},
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DISPUTA_API_KEY", raising=False)
    app = server.create_app(tmp_path / "redaction.sqlite3")
    client = app.test_client()
    registered = client.post("/api/auth/register", json={
        "name": "Сотрудник", "email": "employee@example.test", "password": token_urlsafe(16),
    })
    assert registered.status_code == 201
    return client


def test_preview_preserves_conditions_without_changing_original(client):
    original = deepcopy(INPUTS)
    response = client.post("/api/privacy/redact", json={
        "inputs": original, "terms": ["Анна Примерова", "Анной Примеровой"],
    })
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    result = response.json
    values = result["inputs"]
    assert original == INPUTS
    assert values["deal"] == original["deal"]
    assert "1.1. Стоимость 89 123 456 789 рублей. Оплата — 30 дней." in values["contract"]
    assert values["title"] == "Сделка с [скрыто А]"
    assert "Для сделки с [скрыто А] срок 30 дней." in values["policy"]
    assert "[скрыто Б], [почта А], [телефон А]" in values["contract"]
    assert values["template"] == "Тел.: [телефон А], [почта А], [скрыто Б]."
    assert values["contract"].endswith("БИК [БИК А], р/с № [счёт А], к/с [счёт Б].")
    assert result["total"] == 17
    assert result["counts"] == {"account": 2, "bic": 1, "email": 2, "inn": 1, "kpp": 1,
                                "manual": 4, "ogrn": 1, "passport": 1, "phone": 2, "snils": 2}
    assert "000000000001" not in response.text
    assert "demo@example.test" not in response.text
    assert client.get("/api/drafts").json == []
    assert client.get("/api/draft").json["inputs"] is None
    assert client.get("/api/reports").json == []


def test_marker_collision_and_repeated_preview(client):
    inputs = {**INPUTS, "title": "Уже скрыто [почта А]"}
    response = client.post("/api/privacy/redact", json={"inputs": inputs})
    assert response.status_code == 200
    values = response.json["inputs"]
    assert "[почта Б]" in values["contract"]
    second = client.post("/api/privacy/redact", json={"inputs": values})
    assert second.json["total"] == 0
    assert second.json["inputs"] == values


def test_incomplete_documents_and_phone_formats(client):
    result = client.post("/api/privacy/redact", json={"inputs": {
        "title": "", "template": "", "policy": "", "deal": {
            "amount": "", "payment_days": "", "acceptance_days": "",
        },
        "contract": "8 901 123 45 67; 8-901-123-45-67; 8 (901) 123 45 67; тел. 901 123 45 67.\n"
                    "Оплата 8 901 123 456 руб. 1.2. Согласовано с Анной Примеровой.",
    }})
    assert result.status_code == 200
    assert result.json["counts"]["phone"] == 4
    contract = result.json["inputs"]["contract"]
    assert contract.count("[телефон А]") == 4
    assert "Оплата 8 901 123 456 руб. 1.2. Согласовано с Анной Примеровой." in contract


@pytest.mark.parametrize("values", [{"terms": ["а"]}, {"terms": [True]}, {"terms": ["имя"] * 25},
                                     {"terms": {"phrase": "пример"}}, {"extra": True},
                                     {"inputs": {**INPUTS, "contract": "a" * 500_001}}])
def test_bad_request_with_invalid_input(client, values):
    response = client.post("/api/privacy/redact", json={"inputs": INPUTS, **values})
    assert response.status_code == 400
    assert "demo@example.test" not in response.text


def test_redaction_requires_session(client):
    stranger = client.application.test_client()
    response = stranger.post("/api/privacy/redact", json={"inputs": INPUTS})
    assert response.status_code == 401
    assert "demo@example.test" not in response.text
