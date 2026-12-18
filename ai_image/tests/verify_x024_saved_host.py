"""Check the new binding against actual X-024 saved GETs and synthetic failures."""
from argparse import ArgumentParser
from base64 import b64encode
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from secrets import token_urlsafe
import sqlite3
import sys
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from delivery_receipt import (bind_dispatch, check_content_handoff, delivery_receipt, digest,
                              json_digest, verify_bytes)


URL = "/stores/lab/internal/research/image-operations/v1/jobs/pair"
STORE = "00000000-0000-4000-8000-000000000001"
JOB = "00000000-0000-4000-8000-000000000002"
PHOTO = "00000000-0000-4000-8000-000000000003"
MENU = "00000000-0000-4000-8000-000000000004"
SESSION = "00000000-0000-4000-8000-000000000005"
ATTEMPTS = {"sns": 1, "landing": 1}


def rejected(code, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as exc:
        assert str(exc) == code, str(exc)
    else:
        raise AssertionError(f"Expected {code}")


def owner_record(owner):
    return {"id": JOB, "store_id": STORE, "state": "processing", "version": 3,
            "created_at": "2026-12-10T09:00:00+09:00", "updated_at": "2026-12-10T09:00:01+09:00",
            "input_snapshot": {
                "schema_version": 1,
                "store": {"id": STORE, "name": owner["business"]["mark"],
                          "category_code": "street_food", "category_name": "간식"},
                "menus": [{"id": MENU, "name": owner["product"], "price": 5000,
                           "currency": "KRW", "is_sold_out": False}],
                "featured_menu_id": MENU,
                "session": {"id": SESSION, "start_at": "2026-12-12T17:00:00+09:00",
                            "end_at": "2026-12-12T21:00:00+09:00", "place_name": owner["business"]["place"],
                            "region_code": None, "latitude": None, "longitude": None},
                "mood": None, "promotion": None}}


def verify(client, owner, photo):
    real = client.get(URL).raise_for_status().json()
    handoff = client.get(URL + "/content-handoff").raise_for_status().json()
    examples = json.loads((Path(__file__).resolve().parents[1] / "docs/x024/examples.json").read_bytes())
    assert examples["examples"]["status_rendered"]["body"] == real
    assert examples["examples"]["content_handoff"]["body"] == handoff
    request = {"job": owner, "photo_base64": b64encode(photo).decode(), "photo_sha256": digest(photo)}
    source_asset = {"id": PHOTO, "store_id": STORE, "sha256": digest(photo)}
    kwargs = {"photo_asset": source_asset, "submission": request, "job_id": "pair"}
    record = owner_record(owner)
    rejected("VALIDATED_BRIEF_REQUIRED", bind_dispatch, record, **kwargs)
    dispatch = bind_dispatch(record, **kwargs, allow_archive_fixture=True)
    assert record["version"] == 3 and dispatch.image_revision == 1
    rejected("BACKEND_SNAPSHOT_BINDING_MISMATCH", bind_dispatch, record,
             **{**kwargs, "photo_asset": {**source_asset, "store_id": JOB}}, allow_archive_fixture=True)
    rejected("SOURCE_HASH_MISMATCH", bind_dispatch, record,
             **{**kwargs, "photo_asset": {**source_asset, "sha256": "0" * 64}}, allow_archive_fixture=True)
    receipt = delivery_receipt(dispatch, real, ATTEMPTS)
    assert len(receipt["assets"]) == 8 and receipt["image_status"] == "rendered"
    sample = examples["image_to_storage_candidate"]
    assert sample["binding"] == receipt["binding"]
    assert sample["asset"] == receipt["assets"][sample["asset_name"]]
    for name, meta in receipt["assets"].items():
        response = client.get(URL + "/assets/" + name).raise_for_status()
        verify_bytes(meta, response.content, content_type=response.headers["content-type"],
                     content_length=int(response.headers["content-length"]))
    assert check_content_handoff(dispatch, real, handoff, owner) == {
        "image_size_eligible": True, "post_ready": False, "reason": "BRIEF_REQUIRED"}
    assert delivery_receipt(dispatch, real, ATTEMPTS) == receipt
    for key, value in (("job_id", "other"), ("source_sha256", "0" * 64), ("revision", 2),
                       ("owner_sha256", "1" * 64), ("parent_job_id", "wrong-parent")):
        rejected("STALE_OR_MISBOUND_IMAGE_RESULT", delivery_receipt,
                 dispatch, {**real, key: value}, ATTEMPTS)
    rejected("STALE_OR_UNEXPECTED_CHANNEL_ATTEMPT", delivery_receipt, dispatch, real,
             {"sns": 1, "landing": 2})

    # Model a failed or interrupted sibling without replacing the actual successful bytes.
    partial = deepcopy(real)
    partial["status"] = "partial"
    for name in partial["channels"]["landing"]["files"]:
        del partial["artifacts"][name]
    failed = {"status": "failed", "attempt": 1, "retry_safe": True}
    partial["channels"]["landing"] = failed
    recovered = delivery_receipt(dispatch, partial, ATTEMPTS)
    assert len(recovered["assets"]) == 6 and recovered["channels"]["landing"]["retry_safe"]
    assert recovered["assets"]["final.png"] == receipt["assets"]["final.png"]
    for state in ("hold", "interrupted", "cancelled"):
        partial["channels"]["landing"] = {**failed, "status": state}
        decision = delivery_receipt(dispatch, partial, ATTEMPTS)
        assert decision["image_status"] == "partial" and not decision["channels"]["landing"]["retry_safe"]
        assert decision["needs_reconciliation"] == (state == "interrupted")
    partial["channels"]["landing"]["status"] = partial["status"] = "cancel_requested"
    assert delivery_receipt(dispatch, partial, ATTEMPTS)["image_status"] == "cancel_requested"

    edited_owner = {**owner, "business": {**owner["business"], "time": "11:30–20:30"}}
    failed_edit = replace(dispatch, image_job_id="edit-v2", image_parent_job_id="pair",
                          image_revision=2, owner_sha256=json_digest(edited_owner))
    edit_status = {**real, "job_id": "edit-v2", "parent_job_id": "pair", "revision": 2,
                   "owner_sha256": failed_edit.owner_sha256, "status": "partial", "channels": {
                       **real["channels"], "sns": {"status": "hold", "attempt": 1},
                       "thumbnail": {"status": "hold", "files": []}},
                   "artifacts": {name: real["artifacts"][name] for name in real["channels"]["landing"]["files"]}}
    decision = delivery_receipt(failed_edit, edit_status, ATTEMPTS)
    assert set(decision["assets"]) == {"landing.png", "landing-result.json"}
    assert delivery_receipt(dispatch, real, ATTEMPTS) == receipt
    rejected("STALE_CONTENT_HANDOFF", check_content_handoff, failed_edit, edit_status, handoff, edited_owner)

    thumbnail = client.get(URL + "/assets/app-512.jpg").raise_for_status().content
    meta = receipt["assets"]["app-512.jpg"]
    for body, mime, length in ((thumbnail[:-1] + bytes([thumbnail[-1] ^ 1]), "image/jpeg", len(thumbnail)),
                               (thumbnail, "image/png", len(thumbnail)),
                               (thumbnail, "image/jpeg", len(thumbnail) - 1)):
        rejected("FILE_INTEGRITY_MISMATCH", verify_bytes, meta, body, content_type=mime, content_length=length)
    rejected("RASTER_CONTRACT_MISMATCH", verify_bytes, {**meta, "height": 511}, thumbnail,
             content_type="image/jpeg", content_length=len(thumbnail))
    swapped = deepcopy(real)
    swapped["artifacts"]["app-512.jpg"]["derived_from_sha256"] = "2" * 64
    rejected("THUMBNAIL_PROVENANCE_MISMATCH", delivery_receipt, dispatch, swapped, ATTEMPTS)

    brief = {"keep": ["round outline"], "visual": ["browned edge"], "appeal": "고소하게 구운 가장자리",
             "experience": {"when": ["시장 걷는 날"], "who": ["친구와"], "feeling": ["출출할 때"]}, "mood": "없음"}
    brief_request = {**request, "job": {**owner, "design_brief": brief}}
    accepted_brief = {"content": brief, "issues": [], "source_sha256": request["photo_sha256"],
                      "input_snapshot_sha256": dispatch.input_snapshot_sha256}
    rejected("VALIDATED_BRIEF_MISMATCH", bind_dispatch, record,
             **{**kwargs, "submission": brief_request}, validated_brief={**accepted_brief, "issues": ["mock"]})
    rejected("STALE_BRIEF_BINDING", bind_dispatch, record,
             **{**kwargs, "submission": brief_request}, validated_brief={**accepted_brief, "source_sha256": "0" * 64})
    bind_dispatch(record, **{**kwargs, "submission": brief_request}, validated_brief=accepted_brief)
    # Contract example is read-only, with an actual Image status and synthetic owner IDs.
    return {"x024_archive_gets": {"asset_count": 8, "backend_ids": "synthetic",
                                 "post": "BRIEF_REQUIRED", "receipt": receipt},
            "examples_matched_actual_responses": ["status_rendered", "content_handoff"],
            "mock_checks": ["wrong_store_or_photo", "wrong_job_parent_revision_or_digest", "stale_attempt",
                            "same_receipt", "partial_success", "cancel_pending_or_confirmed",
                            "interrupted_reconciliation", "failed_edit_parent_preserved",
                            "stale_content_handoff", "file_hash_mime_length_dimensions",
                            "thumbnail_provenance", "brief_required_provenance_and_issue_checked"],
            "generation_calls": 0, "backend_or_r2_network_calls": 0}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--research-root", type=Path, required=True)
    parser.add_argument("--archive-db", type=Path)
    args = parser.parse_args()
    root = args.research_root.resolve(strict=True)
    source = args.archive_db or root / "design-codex-lab/X-024-art1-rc1/offline-pair/store/operations.sqlite"
    sys.path.insert(0, str(root / "pipeline-c/engine-host/x024-art1-rc1"))
    from run_candidate import create_app

    with TemporaryDirectory() as directory:
        state = Path(directory)
        db = state / "service/lab/operations.sqlite"
        db.parent.mkdir(parents=True)
        with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro&immutable=1", uri=True)) as src:
            with closing(sqlite3.connect(db)) as dst:
                src.backup(dst)
            owner, photo = src.execute("SELECT owner, photo FROM jobs WHERE id='pair'").fetchone()
        token = token_urlsafe(32)
        app = create_app(state, "lab", token)
        # No app lifespan or worker, only ASGI GETs against the copied store.
        client = TestClient(app, headers={"Authorization": "Bearer " + token})
        try:
            print(json.dumps(verify(client, json.loads(owner), photo), ensure_ascii=False, indent=2))
        finally:
            client.close()


if __name__ == "__main__":
    main()
