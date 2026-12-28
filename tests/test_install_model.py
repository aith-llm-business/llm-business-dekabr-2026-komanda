"""Воспроизводим докачку и контроль целостности весов без сети."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

import install_model as loader


@pytest.fixture
def weights(tmp_path, monkeypatch):
    raw = b"abc1234567"
    monkeypatch.setattr(loader, "CHUNK", 4)
    monkeypatch.setattr(loader, "MODELS", {"example": {
        "name": "local", "size": len(raw), "sha256": sha256(raw).hexdigest(),
    }})
    monkeypatch.setattr(loader.time, "sleep", lambda _: None)
    file = tmp_path / "local-Q4_K_M.gguf"
    parts = tmp_path / (file.name + ".ranges")
    parts.mkdir()
    (parts / "0").write_bytes(raw[:4])
    (parts / "4").write_bytes(b"bad")
    calls = []

    def curl(args, **kwargs):
        assert args[args.index("--proto") + 1] == "=https"
        assert args[args.index("--proto-redir") + 1] == "=https"
        start, end = map(int, args[args.index("--range") + 1].split("-"))
        calls.append((start, end))
        Path(args[args.index("--output") + 1]).write_bytes(raw[start:end + 1])
        return SimpleNamespace(returncode=0, stdout=b"206")

    monkeypatch.setattr(loader.subprocess, "run", curl)
    return raw, file, parts, calls


def test_resume_download_including_short_last_part(weights, tmp_path):
    raw, file, parts, calls = weights
    loader.install("example", tmp_path, workers=1)
    assert calls == [(4, 7), (8, 9)]
    assert file.read_bytes() == raw and not parts.exists()
    loader.install("example", tmp_path)
    assert len(calls) == 2


def test_invalid_existing_weights_are_not_overwritten(weights, tmp_path):
    _, file, _, calls = weights
    file.write_bytes(b"unrecognized")
    with pytest.raises(ValueError, match="Контрольная сумма"):
        loader.install("example", tmp_path)
    assert file.read_bytes() == b"unrecognized" and not calls


def test_hash_mismatch_does_not_publish_weights(weights, tmp_path):
    _, file, parts, _ = weights
    (parts / "0").write_bytes(b"xxxx")
    with pytest.raises(ValueError, match="SHA-256"):
        loader.install("example", tmp_path)
    assert not file.exists() and not list(tmp_path.glob("*.assembling"))


def test_download_outage_preserves_finished_parts(weights, tmp_path, monkeypatch):
    raw, file, parts, _ = weights
    monkeypatch.setattr(loader.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=28, stdout=b""))
    with pytest.raises(RuntimeError, match="Обрыв"):
        loader.install("example", tmp_path)
    assert not file.exists() and (parts / "0").read_bytes() == raw[:4]
    assert not list(parts.glob("*.download"))
