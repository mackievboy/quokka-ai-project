"""Exercise the generation API without a running ComfyUI server or GPU."""

import json
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import main as api


class GenerateResponseTests(unittest.TestCase):
    def call_generate(self, upstream_response=None, request_error=None):
        requests = []

        def handle_request(request):
            requests.append(request)
            if request_error is not None:
                raise request_error("Simulated ComfyUI connection failure", request=request)
            return upstream_response

        upstream_client = httpx.AsyncClient(
            transport=httpx.MockTransport(handle_request)
        )
        with patch.object(api.httpx, "AsyncClient", return_value=upstream_client):
            with TestClient(api.app, raise_server_exceptions=False) as client:
                response = client.post("/tests/generate")

        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].method, "POST")
        self.assertEqual(requests[0].url.path, "/prompt")
        return response

    @staticmethod
    def json_response(payload, status_code=200):
        # Explicit serialization also creates a real JSON null body for None.
        return httpx.Response(
            status_code,
            content=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )

    def test_valid_prompt_id_returns_accepted(self):
        response = self.call_generate(
            self.json_response({"prompt_id": "test-job-123", "number": 0})
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(
            response.json(),
            {"status": "accepted", "prompt_id": "test-job-123"},
        )

    def test_missing_prompt_id_returns_bad_gateway(self):
        response = self.call_generate(self.json_response({}))

        self.assertEqual(response.status_code, 502)
        self.assertIsInstance(response.json()["detail"], str)

    def test_invalid_prompt_ids_return_bad_gateway(self):
        for prompt_id in (None, "", " \t\r\n", 0, 123, True, [], {}):
            with self.subTest(prompt_id=prompt_id):
                response = self.call_generate(
                    self.json_response({"prompt_id": prompt_id})
                )

                self.assertEqual(response.status_code, 502)
                self.assertIsInstance(response.json()["detail"], str)

    def test_non_object_json_returns_bad_gateway(self):
        for payload in (None, [], ["test-job-123"], "test-job-123", 123, True):
            with self.subTest(payload=payload):
                response = self.call_generate(self.json_response(payload))

                self.assertEqual(response.status_code, 502)
                self.assertIsInstance(response.json()["detail"], str)

    def test_invalid_json_returns_bad_gateway(self):
        for content in (b"", b"not JSON", b'{"prompt_id":', b"\xff"):
            with self.subTest(content=content):
                response = self.call_generate(httpx.Response(200, content=content))

                self.assertEqual(response.status_code, 502)
                self.assertIsInstance(response.json()["detail"], str)

    def test_upstream_http_errors_remain_bad_gateway(self):
        for status_code in (400, 500):
            with self.subTest(status_code=status_code):
                response = self.call_generate(
                    self.json_response({"error": "rejected"}, status_code)
                )

                self.assertEqual(response.status_code, 502)

    def test_connection_failures_remain_service_unavailable(self):
        for request_error in (httpx.ConnectError, httpx.ReadTimeout):
            with self.subTest(request_error=request_error.__name__):
                response = self.call_generate(request_error=request_error)

                self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
