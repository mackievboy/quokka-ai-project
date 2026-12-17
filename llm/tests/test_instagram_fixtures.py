"""Capture real internal HTTP envelopes against mocked Meta, without external calls."""
import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from tests.test_instagram_api import (
    AUTH, CALL_ID, START, _ClosingFakeMeta, _isolate, post_prepare, prepare_body,
    publish_requests, use_preparer,
)
from tests.test_instagram import meta_error, ok_id, status
from datetime import timedelta

FIXTURE = Path(__file__).parent / "fixtures/instagram_prepare/responses.json"
CASES = (
    "precheck_failed", "rejected_without_container", "rejected_with_container",
    "unknown_sent_without_container", "unknown_sent_with_container",
    "unknown_attempt_unconfirmed", "prepared", "headers_received_body_lost",
)


def produce(name):
    def lose_after_headers():
        trace = meta.requests[-1].extensions["trace"]
        trace("http11.send_request_headers.started", {"request": SimpleNamespace(method=b"POST")})
        trace("http11.send_request_headers.complete", {})
        if name == "headers_received_body_lost":
            trace("http11.receive_response_headers.complete", {
                "return_value": (b"HTTP/1.1", 200, b"OK", [(b"x-fb-request-id", b"fixture-meta-id")])})
        return httpx2.ReadError("synthetic response loss")

    replies = {
        "precheck_failed": (),
        "rejected_without_container": (meta_error(400, 190, 463),),
        "rejected_with_container": (ok_id("400"), meta_error(400, 190, 463)),
        "unknown_sent_without_container": (lose_after_headers,),
        "unknown_sent_with_container": (ok_id("400"), httpx2.ReadError("synthetic response loss")),
        "unknown_attempt_unconfirmed": (httpx2.ReadError("synthetic unknown transport"),),
        "prepared": (ok_id("400"), status("FINISHED")),
        "headers_received_body_lost": (lose_after_headers,),
    }
    meta = use_preparer(_ClosingFakeMeta(*replies[name]))
    request = prepare_body()
    if name == "precheck_failed":
        request["deadline_at"] = (START + timedelta(seconds=60)).isoformat()
    response = post_prepare(request, {**AUTH, "Idempotency-Key": "fixture-" + name})
    assert not publish_requests(meta)
    # No retry of the failing request. A successful create may be followed by one GET.
    assert len(meta.requests) == len(replies[name])
    body = response.json()
    expected = {
        "precheck_failed": ("PRECHECK_FAILED", False, None),
        "rejected_without_container": ("META_REJECTED", True, None),
        "rejected_with_container": ("META_REJECTED", True, "400"),
        "unknown_sent_without_container": ("META_UNKNOWN", True, None),
        "unknown_sent_with_container": ("META_UNKNOWN", True, "400"),
        "unknown_attempt_unconfirmed": ("META_UNKNOWN", None, None),
        "prepared": ("PREPARED", True, "400"),
        "headers_received_body_lost": ("META_UNKNOWN", True, None),
    }
    assert (body["outcome"], body["meta_attempted"], body["container_id"]) == expected[name]
    if name == "headers_received_body_lost":
        assert body["meta_request_id"] == "fixture-meta-id"
    return {
        "name": name,
        "source": "mock_meta_actual_llm_http",
        "request_identifiers": {"request_id": request["request_id"], "prepare_call_id": CALL_ID,
                                "idempotency_key": "fixture-" + name},
        "http_status": response.status_code,
        "response_headers": dict(response.headers),
        "response_json": body,
        "expected_backend": {
            "action": "accept_prepared" if name == "prepared" else "preserve_failure_and_hold",
            "preserve_null": True, "automatic_retry_allowed": False, "reapproval_allowed": False,
        },
        "test": "tests/test_instagram_fixtures.py::test_producer_fixture[" + name + "]",
    }


@pytest.mark.parametrize("name", CASES)
def test_producer_fixture(name):
    actual = produce(name)
    if os.environ.get("QUOKKA_WRITE_FIXTURES") == "1":
        existing = json.loads(FIXTURE.read_text(encoding="utf-8")) if FIXTURE.exists() else {}
        existing[name] = actual
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert actual == json.loads(FIXTURE.read_text(encoding="utf-8"))[name]


def invalid_cases(valid):
    cases = {}
    for name in ("correlation_mismatch", "wrong_type", "missing_required", "unregistered_field", "oversized"):
        item = copy.deepcopy(valid)
        item.update(name=name, source="synthetic_backend_decoder_negative")
        body = item["response_json"]
        if name == "correlation_mismatch":
            body["prepare_call_id"] = "00000000-0000-4000-8000-000000000099"
        elif name == "wrong_type":
            body["meta_attempted"] = "false"
        elif name == "missing_required":
            del body["container_id"]
        elif name == "unregistered_field":
            body["unexpected_field"] = "synthetic"
        else:
            body["caption"] = "x" * 65537
        item["response_headers"] = {"content-type": "application/json"}
        item["expected_backend"].update(action="reject_response_and_hold")
        if name == "unregistered_field":
            item["expected_backend"].update(action="apply_agreed_unknown_field_policy_and_validate_known_fields")
        if name == "oversized":
            item["expected_backend"]["test_response_limit_bytes"] = 65536
        item["test"] = "tests/test_instagram_fixtures.py::test_negative_fixture_integrity"
        cases[name] = item
    return cases


def test_negative_fixture_integrity():
    valid = produce("prepared")
    actual = invalid_cases(valid)
    path = FIXTURE.with_name("decoder-negative.json")
    if os.environ.get("QUOKKA_WRITE_FIXTURES") == "1":
        path.write_text(json.dumps(actual, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert actual == json.loads(path.read_text(encoding="utf-8"))
    assert len(json.dumps(actual["oversized"]["response_json"]).encode()) > 65536


@pytest.mark.parametrize("name", ["normal", "orientation_rejected", "gamma_rejected"])
def test_jpeg_fixture(name):
    import base64
    from hashlib import sha256
    from tests.test_sns_jpeg import metadata_png, exif_orientation
    from tests.test_instagram_api import http

    chunks = {
        "normal": (), "orientation_rejected": ((b"eXIf", exif_orientation(6)),),
        "gamma_rejected": ((b"gAMA", b"\x00\x01\x86\xa0"),),
    }
    path = FIXTURE.parent.parent / "sns_jpeg.json"
    if os.environ.get("QUOKKA_WRITE_FIXTURES") == "1":
        png = metadata_png(*chunks[name])
        request = {"png_base64": base64.b64encode(png).decode("ascii"), "expected_png_sha256": sha256(png).hexdigest()}
    else:
        # Replay the captured input bytes, independent of the PNG encoder build.
        request = json.loads(path.read_text(encoding="utf-8"))[name]["request_json"]
    response = http.post("/instagram/convert-jpeg", json=request, headers=AUTH)
    assert response.status_code == (200 if name == "normal" else 422)
    body = response.json()
    if name == "normal":
        jpeg = base64.b64decode(body["jpeg_base64"], validate=True)
        assert body["jpeg_sha256"] == sha256(jpeg).hexdigest()
        assert body["source_png_sha256"] == request["expected_png_sha256"]
        assert (body["width"], body["height"], body["byte_length"]) == (80, 100, len(jpeg))
    else:
        assert body["error"]["code"] == "SOURCE_PNG_INVALID"
    item = {"source": "actual_llm_http", "request_json": request, "http_status": response.status_code,
            "response_headers": dict(response.headers), "response_json": body,
            "test": "tests/test_instagram_fixtures.py::test_jpeg_fixture[" + name + "]"}
    path = FIXTURE.parent.parent / "sns_jpeg.json"
    if os.environ.get("QUOKKA_WRITE_FIXTURES") == "1":
        records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        records[name] = item
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert item == json.loads(path.read_text(encoding="utf-8"))[name]


CAPTION_VECTORS = json.loads(FIXTURE.with_name("caption-vectors.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("vector", CAPTION_VECTORS, ids=lambda vector: vector["name"])
def test_caption_fixed_vector(vector):
    from hashlib import sha256
    from app.main import app
    from app.publishing.api import get_instagram_client_factory
    from tests.test_instagram_api import http

    def blocked_factory():
        pytest.fail("Preview must not create a Meta client")

    app.dependency_overrides[get_instagram_client_factory] = blocked_factory
    preview = http.post("/instagram/preview", json={"store": vector["store"]}, headers=AUTH)
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "no-store"
    assert preview.json() == {"caption": vector["expected_caption"]}

    meta = use_preparer(_ClosingFakeMeta(ok_id("400"), status("FINISHED")))
    request = prepare_body(stores=[vector["store"]])
    # Use a synthetic URL without a real signature or credentials.
    request["images"] = ["https://assets.example.test/fixture.jpg"]
    prepared = post_prepare(request)
    assert prepared.status_code == 200
    assert prepared.json()["caption"] == preview.json()["caption"] == vector["expected_caption"]
    assert sha256(prepared.json()["caption"].encode("utf-8")).hexdigest() == vector["caption_sha256"]
    assert meta.form(0)["caption"] == vector["expected_caption"]
    assert len(meta.requests) == 2
    assert not publish_requests(meta)
