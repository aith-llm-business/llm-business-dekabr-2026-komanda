"""Проверки независимости индекса, структуры, переноса смысла и границ контекста."""

import json
from pathlib import Path

import pytest

from review.engine import analyze
from review.retrieval import LABELS, QUERIES, Retriever, clauses, evidence, select_lines


@pytest.fixture
def kit():
    return json.loads((Path(__file__).parents[1] / "examples/02-clean.json").read_text(encoding="utf-8"))


def test_four_sources_have_distinct_citable_hits(kit):
    expected = {
        "amount": {"contract": "п. 2.1", "template": "п. 2.1", "policy": "п. 1.1", "deal": "480000"},
        "payment": {"contract": "п. 2.2", "template": "п. 2.1", "policy": "п. 1.1", "deal": "30"},
        "acceptance": {"contract": "п. 3.1", "template": "п. 3.1", "policy": "п. 1.1", "deal": "5"},
        "price_change": {"contract": "п. 2.3", "template": "п. 2.2", "policy": "п. 2.1"},
        "act": {"contract": "п. 3.3", "template": "п. 3.2", "policy": "п. 2.2"},
        "confidentiality": {"contract": "п. 4.1", "template": "п. 4.1", "policy": "п. 2.3"},
    }
    trace = evidence(kit, 1)
    assert set(trace) == set(QUERIES)
    for code, hits in trace.items():
        assert {item["source"]: item["text"] if item["source"] == "deal" else item["location"]
                for item in hits} == expected[code]
        for item in hits:
            assert item["score"] > 0
            if item["source"] != "deal":
                assert item["text"] in kit[item["source"]]
            if item["source"] in ("template", "policy"):
                assert item["version"] in kit[item["source"]] and item["version"]


@pytest.mark.parametrize("query,location", [
    ("Гонорар исполнителя", "п. 2.1"),
    ("Когда поступят деньги?", "п. 2.2"),
    ("Может ли подрядчик повысить тариф?", "п. 2.3"),
    ("Сколько дней на проверку отчёта?", "п. 3.1"),
    ("Двусторонний документ", "п. 3.3"),
    ("Можно сообщать посторонним?", "п. 4.1"),
])
def test_search_understands_paraphrases(kit, query, location):
    hit, = Retriever(kit).search(query, 1, "contract")
    assert hit.location == location


def test_lexical_retrieval_and_scope(kit):
    index = Retriever(kit)
    item, = index.search("Рекомендации к отчёту", 1, "contract")
    assert item.location == "п. 1.1"
    assert index.search("нотариальная доверенность") == []
    hit, = index.search("Срок оплаты по сделке")
    assert hit.source == "deal" and hit.text == str(kit["deal"]["payment_days"])
    item, = index.search("п. 2.2 в шаблоне")
    assert item.source == "template" and "письменному соглашению" in item.text
    assert {item.location for item in index.search("раздел 2 в договоре")} == {"п. 2.1", "п. 2.2", "п. 2.3"}


def test_archived_block_is_excluded_before_ranking_and_rules(kit):
    kit["policy"] = (
        "Архивная редакция № 1\n5.1. Оформление акта не требуется.\n"
        "5.2. Срок оплаты составляет 17 календарных дней после подписания акта.\n"
        "Текущая редакция от 17.12.2026\n" + kit["policy"]
    )
    idx = Retriever(kit)
    assert all("17 календарных" not in hit.text for hit in idx.search("оплата", source="policy"))
    assert not idx.search("п. 5.1 в регламенте")
    assert analyze(kit) == []
    kit["policy"] += "\n5.1. Оформление акта не требуется."
    issue, = analyze(kit)
    assert issue["code"] == "act" and issue["severity"] == "clarify"


def test_contract_cannot_switch_off_a_contradictory_clause(kit):
    kit["contract"] += "\n[Архив]\n9.7. Оплата производится в течение 12 календарных дней после подписания акта."
    issue, = analyze(kit)
    assert issue["code"] == "payment"
    assert {"п. 9.7", "п. 2.2"} == {pos for pos in ("п. 9.7", "п. 2.2") if pos in issue["reason"]}


def test_search_is_local_and_never_uses_labels(kit):
    index = Retriever(kit)
    kit["expected"] = {"amount": {"quote": "Запрещённая подсказка"}}
    kit["title"] = "Цена 7 рублей"
    kit["contract"] = "Новый текст."
    assert not index.search("запрещённая подсказка")
    assert "480 000" in index.search("стоимость", 1, "contract")[0].text
    assert not Retriever(kit).search("стоимость", 1, "contract")


def test_late_sections_are_selected_with_limited_budget(kit):
    filler = "\n".join(f"6.{i}. Сведения о способе связи предоставляются в личном кабинете." for i in range(250))
    kit["contract"] = filler + "\n" + kit["contract"]
    selected = select_lines(kit, max_chars=650)
    assert 0 < len("\n".join(selected)) <= 650
    assert all(text in kit["contract"] for text in selected)
    assert {row.split()[0] for row in selected} >= {"2.1.", "2.2.", "2.3.", "3.1.", "3.3.", "4.1."}
    assert [kit["contract"].index(s) for s in selected] == sorted(kit["contract"].index(s) for s in selected)
    assert selected == select_lines(kit, 650)


def test_rules_check_contradictions_beyond_top_hits(kit):
    kit["contract"] += "\n" + "\n".join(
        f"8.{i}. Срок оплаты составляет 30 календарных дней после подписания акта." for i in range(30)
    )
    kit["contract"] += "\n9.1. Деньги перечисляются в течение 2 календарных дней после подписания акта."
    assert not any("9.1." in s for s in select_lines(kit, max_chars=625))
    item, = analyze(kit)
    assert item["code"] == "payment" and item["severity"] == "clarify"
    assert "п. 9.1" in item["reason"]


def test_numbered_and_unnumbered_headings_preserve_exact_quotes():
    text = "Оплата\nЦена услуг — 420 000 ₽.\n2. Сроки\n2.1. Оплата в течение 20 дней. 2.2. Начало срока от акта."
    rows = clauses(text)
    assert [row.location for row in rows] == ["Оплата", "п. 2.1", "п. 2.2"]
    assert rows[-1].section == "Раздел 2. Сроки"
    assert all(row.text in text for row in rows)


def test_oversized_pdf_line_is_split_without_hallucinating_text():
    long = "1.1. " + "Абзац с общими условиями. " * 120 + "Общая цена услуг составляет 900 000 рублей."
    rows = clauses(long)
    assert len(rows) > 2
    assert all(row.text in long and len(row.text) <= 720 and row.location == "п. 1.1" for row in rows)
    hit, = Retriever({"contract": long}).search("стоимость", 1)
    assert "900 000" in hit.text


def test_safe_bounds(kit):
    idx = Retriever(kit)
    assert set(idx.rows) == set(LABELS)
    for bad in (0, -1, True, 101, 2.5):
        with pytest.raises(ValueError):
            idx.search("оплата", bad)
    with pytest.raises(ValueError):
        idx.search("X" * 2001)
    with pytest.raises(ValueError):
        idx.search("оплата", source="expected")
    with pytest.raises(ValueError):
        select_lines(kit, 0)
