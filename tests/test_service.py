"""Контракт WSGI и защитные свойства сервиса. Внешняя сеть не нужна."""
import io
import json
import unittest
from unittest.mock import patch

import serve
from sverka import service


def request(document="02", **fields):
    deal = {"amount": 480000, "payment_days": 30, "acceptance_days": 5}
    return {"document": document, "deal": {**deal, **fields}}


class ServiceTests(unittest.TestCase):
    def call(self, payload=b"", *, method="POST", expected=200,
             mime="application/json; charset=utf-8", length=None):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        env = {
            "PATH_INFO": "/api/review", "REQUEST_METHOD": method,
            "CONTENT_TYPE": mime, "CONTENT_LENGTH": str(len(body) if length is None else length),
            "wsgi.input": io.BytesIO(body),
        }
        response = []
        raw = b"".join(serve.serve(env, lambda status, headers: response.append((status, headers))))
        [(status, headers)] = response
        headers = dict(headers)
        self.assertEqual(int(status.split()[0]), expected, raw[:200])
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(int(headers["Content-Length"]), len(raw))
        if expected == 405:
            self.assertEqual(headers["Allow"], "GET, POST")
        data = json.loads(raw.decode("utf-8"))
        if expected != 200:
            self.assertEqual(set(data), {"error"})
            self.assertTrue(data["error"])
        return data

    def test_http_and_json_errors_do_not_start_analysis(self):
        with patch.object(service, "analyze") as analyze:
            self.call(method="PUT", expected=405)
            self.call(request(), mime="text/plain", expected=415)
            self.call(b"", expected=413)
            self.call(b" " * 1025, expected=413)
            self.call(request(), length="unknown", expected=400)
            for body in (b'{"document":', b"\xff", b"[]", b"null", b"{}{}"):
                with self.subTest(body=body):
                    self.call(body, expected=400)
            analyze.assert_not_called()

    def test_only_catalog_id_and_exact_deal_fields_accepted(self):
        for invalid in (
            request("07"), request(2), request(None), request(["01"]),
            {"document": "02"}, {"document": "02", "deal": {"amount": 100}},
            {**request(), "contract": "private-text"}, request(extra="private-text"),
            {**request(), "decision": "ready"}, {**request(), "deal": []},
        ):
            with self.subTest(payload=invalid):
                result = self.call(invalid, expected=400)
                self.assertNotIn("private-text", result["error"])

    def test_invalid_numbers_rejected_without_coercion(self):
        for name, upper in (("amount", 999999999), ("payment_days", 365), ("acceptance_days", 365)):
            for value in (True, False, "1", 1.5, 0, -1, upper + 1):
                with self.subTest(field=name, value=value):
                    self.call(request(**{name: value}), expected=400)

    def test_missing_or_untrusted_index_blocks_even_a_clean_contract(self):
        index = json.loads((service.DATA / "hints.json").read_text(encoding="utf-8"))
        for modified in ({"sha256": "stale"}, {"model": "other"}, {"hints": {}},
                         {"hints": {"payment": "Пункт из другого договора."}}):
            payload = {"02": {**index["02"], **modified}}
            with self.subTest(change=modified), patch.object(
                type(service.DATA), "read_text", return_value=json.dumps(payload)
            ):
                self.call(request(), expected=503)
        with patch.object(type(service.DATA), "read_text", side_effect=FileNotFoundError("internal")):
            error = self.call(request(), expected=503)
            self.assertNotIn("internal", error["error"])

    def test_no_ready_result_with_missing_values_or_violations(self):
        for body, expected, topics in (
            (request("01"), "revise", {"payment", "price_change", "act"}),
            (request("03"), "clarify", {"payment", "acceptance"}),
            (request("05", amount=95000, payment_days=None), "clarify", {"payment", "confidentiality"}),
            (request(amount=None, payment_days=None, acceptance_days=None), "clarify",
             {"amount", "payment", "acceptance"}),
        ):
            with self.subTest(body=body):
                result = self.call(body)
                self.assertEqual(result["status"], expected)
                self.assertCountEqual([f["code"] for f in result["findings"]], topics)
                self.assertNotIn("Можно передать на согласование", result["protocol"])

    def test_missing_attachment_requires_evidence_not_a_price_guess(self):
        result = self.call(request("06", amount=350000, payment_days=14))
        self.assertEqual(result["status"], "clarify")
        [finding] = result["findings"]
        self.assertEqual(finding["code"], "amount")
        self.assertIn("приложении", finding["quote"])
        self.assertIn("приложение", finding["suggestion"].lower())
        self.assertIn(finding["suggestion"], result["protocol"])

    def test_requests_are_stateless_and_do_not_write_files(self):
        catalog = self.call(method="GET")
        self.assertEqual([d["id"] for d in catalog["documents"]], ["01", "02", "03", "04", "05", "06"])
        with patch("io.open", wraps=io.open) as files, patch("builtins.open", wraps=open) as direct:
            first = self.call(request(amount=487321))
            second = self.call(request())
        for operation in files.call_args_list + direct.call_args_list:
            mode = operation.args[1] if len(operation.args) > 1 else operation.kwargs.get("mode", "r")
            self.assertFalse(set(mode) & set("wax+"), operation)
        self.assertEqual(first["status"], "revise")
        self.assertIn("487321", first["protocol"])
        self.assertEqual(second["status"], "ready")
        self.assertEqual(second["findings"], [])
        self.assertEqual(second["deal"], request()["deal"])
        self.assertNotIn("487321", second["protocol"])
        self.assertNotIn("Решение сотрудника", second["protocol"])
        self.assertEqual(self.call(method="GET"), catalog)
