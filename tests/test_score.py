"""Отрицательный контроль проверки результатов без изменения исходных журналов."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from evaluation.score import compare, read

ROOT = Path(__file__).resolve().parents[1] / "evaluation"


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.case = read(ROOT / "cases.json")[0]
        self.log = read(ROOT / "live" / "T01.json")
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.file = self.folder / "T01.txt"
        self.file.write_bytes((ROOT / "live" / self.file.name).read_bytes())

    def test_rejects_wrong_protocol_and_missing_download(self):
        self.assertFalse(compare(self.case, self.log, self.folder))
        self.file.write_bytes((ROOT / "live" / "T02.txt").read_bytes())
        self.assertTrue(compare(self.case, self.log, self.folder))
        self.file.unlink()
        self.assertTrue(compare(self.case, self.log, self.folder))

    def test_rejects_unsafe_option_bad_source_and_silent_failure(self):
        for field in ("options", "quote", "errors", "duplicate"):
            with self.subTest(field=field):
                log = deepcopy(self.log)
                if field == "options":
                    log["screen"]["options"].append("ready")
                elif field == "quote":
                    log["response"]["findings"][0]["quote"] = "Чужая цитата"
                elif field == "errors":
                    log["errors"].append("Тайм-аут")
                else:
                    log["screen"]["cards"].append(log["screen"]["cards"][0])
                self.assertTrue(compare(self.case, log, self.folder))
