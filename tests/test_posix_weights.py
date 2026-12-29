"""Автономные проверки загрузчика. Вместо весов используем 6 байт."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
from threading import Event

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Загрузчик Linux и macOS")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    namespace = runpy.run_path(str(Path(__file__).parents[1] / "packaging/unix/weights.py"))
    ensure = namespace["ensure"]
    profile = "qwen3-1.7b"
    spec = {"name": "Test", "size": 6, "sha256": sha256(b"abcdef").hexdigest()}
    (tmp_path / "models.json").write_text(json.dumps({profile: spec}))
    directory = tmp_path / "models"
    directory.mkdir()
    target = directory / "Test-Q4_K_M.gguf"
    requests = []

    class Client:
        def open(self, request, timeout):
            assert request.full_url.startswith("https://huggingface.co/")
            requests.append(request.get_header("Range"))
            partial = requests[-1] == "bytes=3-"
            stream = BytesIO(b"def" if partial else b"abcdef")
            stream.status = 206 if partial else 200
            stream.headers = {"Content-Range": "bytes 3-5/6"}
            return stream

    monkeypatch.setattr(namespace["request"], "build_opener", lambda *args: Client())
    return target, requests, lambda mode=profile: ensure(tmp_path, tmp_path, mode, lambda *_: None, Event())


def test_no_network_for_rules_or_an_existing_verified_model(setup):
    target, requests, install = setup
    install("rules")
    assert not target.exists() and not requests
    install()
    install()
    assert target.read_bytes() == b"abcdef" and requests == [None]


def test_resume_and_verify(setup):
    target, requests, install = setup
    partial = target.with_suffix(".gguf.part")
    partial.write_bytes(b"abc")
    install()
    assert requests == ["bytes=3-"]
    assert target.read_bytes() == b"abcdef" and not partial.exists()


def test_bad_partial_is_not_published(setup):
    target, _, install = setup
    partial = target.with_suffix(".gguf.part")
    partial.write_bytes(b"bad")
    with pytest.raises(RuntimeError, match="Контрольная сумма"):
        install()
    assert not target.exists() and not partial.exists()


def test_link_target_not_touched(setup, tmp_path):
    target, requests, install = setup
    other = tmp_path / "outside"
    other.write_bytes(b"unchanged")
    target.with_suffix(".gguf.part").symlink_to(other)
    with pytest.raises(RuntimeError):
        install()
    assert not requests and other.read_bytes() == b"unchanged"
