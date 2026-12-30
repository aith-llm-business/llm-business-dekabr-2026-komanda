"""Контроль версии исторических замеров без модели и изменения исходных журналов."""
from hashlib import sha256
import json
from unittest.mock import Mock

import pytest

from evaluation.defense import release, score, verify


def test_archived_repeat_is_independent_of_current_rules(monkeypatch):
    sources, signature = release.snapshot()
    assert signature == sha256(b"".join(sources.values())).hexdigest()
    for _, name in release.CONFIRMED:
        cfg = score.load(name)["configuration"]
        assert cfg["code_sha256"] == signature and cfg["source_files"] == list(sources)

    # Уже загруженный рабочий движок и его процессы в старом замере не участвуют.
    monkeypatch.setattr("review.server.analyze", Mock(side_effect=AssertionError))
    result = score.calculate()
    assert result["release_sha256"] == signature
    assert result == score.load("metrics.json")


def test_changed_release_archive_rejected_before_unpack(tmp_path, monkeypatch):
    raw = (release.BASE / "release-code.zip").read_bytes()
    (tmp_path / "release-code.zip").write_bytes(raw + b"changed")
    monkeypatch.setattr(release, "ZipFile", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="целостность архива"):
        release.snapshot(tmp_path)


@pytest.mark.parametrize("change", ["one", "both", "order", "model", "incomplete"])
def test_release_requires_both_matching_confirmations(tmp_path, change):
    name = "release-code.zip"
    (tmp_path / name).write_bytes((release.BASE / name).read_bytes())
    for index, (_, path) in enumerate(release.CONFIRMED):
        log = score.load(path)
        cfg = log["configuration"]
        if change == "both" or (index == 1 and change == "one"):
            cfg["code_sha256"] = "0" * 64
        if index == 1:
            if change == "order":
                cfg["source_files"].reverse()
            if change == "model":
                cfg["model_sha256"] = {}
            if change == "incomplete":
                log["complete"] = False
        (tmp_path / path).write_text(json.dumps(log), encoding="utf-8")
    with pytest.raises(ValueError, match="confirmed-z-"):
        release.snapshot(tmp_path)


def test_live_rules_report_separate_source_change(monkeypatch, capsys):
    files, _ = release.snapshot()
    files["review/engine.py"] += b"\n# test\n"
    signature = sha256(b"".join(files.values())).hexdigest()
    monkeypatch.setattr(score.llm, "extract", Mock(side_effect=AssertionError))
    verify.check_current(files, signature)
    output = capsys.readouterr().out
    assert score.fingerprint([score.ROOT / name for name in score.SOURCE]) in output
    assert "Код отличается" in output and "review/engine.py" in output
    assert "историческим запускам" in output
    for series in "XYZ":
        assert "Текущие правила на знакомой серии " + series in output
