"""Проверки выбора весов и восстановления после отказа без запуска сети или моделей."""
import queue
from unittest.mock import Mock

import pytest

from review import llm


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.delenv("SVERKA_MODEL", raising=False)
    monkeypatch.setattr(llm, "installed", lambda key: key in llm.MODELS)
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "close", Mock())
    monkeypatch.setattr(llm, "_process", None)


def test_user_selects_installed_model(ready, monkeypatch):
    assert llm.active_id() == llm.DEFAULT
    monkeypatch.setenv("SVERKA_MODEL", "GEMMA4-E4B")
    assert llm.active_id() == "gemma4-e4b"
    assert llm.model_path(llm.active_id()).name == "gemma-4-E4B-it-Q4_K_M.gguf"
    with pytest.raises(KeyError):
        llm.model_path("../unknown")


@pytest.mark.parametrize("failure", [OSError(), queue.Empty(), RuntimeError(), ValueError()])
def test_missing_first_model_releases_it_and_uses_light(ready,monkeypatch,failure):
    fake = Mock(side_effect=[failure, {"amount": "Стоимость 150 рублей."}])
    monkeypatch.setattr(llm, "_request", fake)
    assert llm.extract({})["amount"].startswith("Стоимость")
    assert llm.diagnostics()["reserve"] and llm.diagnostics()["model_id"] == llm.LIGHT
    assert [call.args[1] for call in fake.call_args_list] == [llm.DEFAULT,llm.LIGHT]


def test_benchmark_never_substitutes_another_model(ready,monkeypatch):
    monkeypatch.setenv("SVERKA_MODEL", "qwen3.5-9b")
    fake = Mock(side_effect=RuntimeError())
    monkeypatch.setattr(llm,"_request",fake)
    with pytest.raises(RuntimeError):
        llm.extract({})
    fake.assert_called_once_with({},"qwen3.5-9b")
    assert not llm.diagnostics()["reserve"]


@pytest.mark.parametrize("bad", [True, -1, 2, 1.0, "0", None])
def test_one_bad_pointer_rejects_entire_model_answer(bad):
    with pytest.raises(RuntimeError):
        llm._select(["Текст"], [1, 1, 0, 0, 1, bad])


def test_retry_selects_shorter_context_and_returns_original(ready, monkeypatch):
    worker = Mock()
    worker.poll.return_value = None
    monkeypatch.setattr(llm,"_process",worker)
    monkeypatch.setattr(llm,"_signature",(llm.LIGHT,"6"))
    monkeypatch.setenv("SVERKA_THREADS","6")
    results = queue.Queue()
    results.put('{"error":"context"}')
    results.put('{"indices":[1,0,0,0,0,0]}')
    monkeypatch.setattr(llm,"_responses",results)
    select = Mock(return_value=["Цена составляет 100 рублей."])
    monkeypatch.setattr(llm,"select_lines",select)
    assert llm._request({},llm.LIGHT) == {"amount":"Цена составляет 100 рублей."}
    assert [c.kwargs["max_chars"] for c in select.call_args_list] == [5200,2500]
