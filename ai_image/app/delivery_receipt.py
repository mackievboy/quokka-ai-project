"""Image-side validation of a delivery against a proposed Backend dispatch binding."""
from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import re
from uuid import UUID

from PIL import Image


FILES = {
    "sns": {"final.png", "base-art.png", "artwork.svg", "information.svg",
            "information-fields.json", "app-512.jpg"},
    "landing": {"landing.png", "landing-result.json"},
}
MEDIA = {"png": "image/png", "jpg": "image/jpeg", "svg": "image/svg+xml",
         "json": "application/json"}
BRIEF_FIELDS = {"keep", "visual", "appeal", "experience", "mood"}
ASSET_LIMIT = 32 * 1024 * 1024
POST_LIMIT = 5 * 1024 * 1024
STATES = {"pending", "running", "cancel_requested", "rendered", "hold", "failed",
          "interrupted", "cancelled"}


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(body):
    return sha256(body).hexdigest()


def json_digest(value):
    # Match the frozen Image host's owner_sha256 serialization.
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8"))


def image_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value)


def is_sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)


@dataclass(frozen=True)
class Dispatch:
    backend_store_id: str
    backend_job_id: str
    input_snapshot_sha256: str
    photo_asset_id: str
    source_sha256: str
    image_job_id: str
    image_parent_job_id: str | None
    image_revision: int
    owner_sha256: str


def bind_dispatch(owner_job, *, photo_asset, submission, job_id, revision=1, parent=None,
                  validated_brief=None, allow_archive_fixture=False):
    """Bind the prepared Image request without translating Backend sale facts."""
    snapshot = owner_job["input_snapshot"]
    supplied_ids = (owner_job["store_id"], owner_job["id"], photo_asset["id"])
    store, job, photo = (str(UUID(value)) for value in supplied_ids)
    require((store, job, photo) == supplied_ids and snapshot["schema_version"] == 1
            and snapshot["store"]["id"] == photo_asset["store_id"] == store,
            "BACKEND_SNAPSHOT_BINDING_MISMATCH")
    require(image_id(job_id) and type(revision) is int and revision >= 1
            and (parent is None if revision == 1 else image_id(parent) and parent != job_id),
            "INVALID_IMAGE_REVISION_BINDING")
    snapshot_sha = json_digest(snapshot)
    source = submission["photo_sha256"]
    owner = submission["job"]
    brief = owner.get("design_brief")
    if brief is None and validated_brief is None:
        require(allow_archive_fixture, "VALIDATED_BRIEF_REQUIRED")
    else:
        require(isinstance(brief, dict) and set(brief) == BRIEF_FIELDS
                and validated_brief is not None and validated_brief["issues"] == []
                and validated_brief["content"] == brief, "VALIDATED_BRIEF_MISMATCH")
        require((validated_brief.get("source_sha256"), validated_brief.get("input_snapshot_sha256")) ==
                (source, snapshot_sha), "STALE_BRIEF_BINDING")
    encoded = submission["photo_base64"]
    require(isinstance(encoded, str) and 0 < len(encoded) <= 4 * ((10 * 1024 * 1024 + 2) // 3),
            "INVALID_BOUND_PHOTO")
    raw = b64decode(encoded, validate=True)
    require(0 < len(raw) <= 10 * 1024 * 1024 and digest(raw) == source == photo_asset["sha256"],
            "SOURCE_HASH_MISMATCH")
    return Dispatch(store, job, snapshot_sha, photo, source, job_id, parent,
                    revision, json_digest(owner))


def delivery_receipt(dispatch, status, expected_attempts):
    """Validate a current Image response before its assets enter a storage step."""
    require((status["job_id"], status["parent_job_id"], status["revision"],
             status["source_sha256"], status["owner_sha256"]) ==
            (dispatch.image_job_id, dispatch.image_parent_job_id, dispatch.image_revision,
             dispatch.source_sha256, dispatch.owner_sha256), "STALE_OR_MISBOUND_IMAGE_RESULT")
    require(set(status["channels"]) == {"sns", "landing", "thumbnail"}
            and set(expected_attempts) == set(FILES), "INVALID_CHANNEL_SET")
    assets = {}
    channels = {}
    for channel, names in FILES.items():
        report = status["channels"][channel]
        attempt = expected_attempts[channel]
        state = report["status"]
        require(type(attempt) is int and attempt >= 1 and type(report["attempt"]) is int
                and report["attempt"] == attempt, "STALE_OR_UNEXPECTED_CHANNEL_ATTEMPT")
        require(state in STATES, "UNKNOWN_CHANNEL_STATE")
        channels[channel] = {"status": state, "attempt": attempt,
                             "retry_safe": state == "failed" and report.get("retry_safe") is True}
        if state != "rendered":
            continue
        require(report["engine_version"] == "X-024-art1-rc1"
                and report["source_sha256"] == dispatch.source_sha256, "ENGINE_RESULT_BINDING_MISMATCH")
        require(len(report["files"]) == len(names) and set(report["files"]) == names,
                "INCOMPLETE_CHANNEL_MANIFEST")
        for name in sorted(names):
            meta = status["artifacts"][name]
            length = meta["byte_length"]
            content_type = MEDIA[name.rsplit(".", 1)[1]]
            require(type(length) is int and 0 < length <= ASSET_LIMIT and meta["size"] == length
                    and meta["media_type"] == content_type and is_sha256(meta["sha256"]),
                    "INVALID_ASSET_METADATA")
            asset_channel = "thumbnail" if name == "app-512.jpg" else channel
            assets[name] = {"channel": asset_channel, "attempt": attempt,
                            "content_type": content_type, "byte_length": length,
                            "sha256": meta["sha256"]}
            if content_type in {"image/png", "image/jpeg"}:
                require(all(type(meta[key]) is int and meta[key] > 0 for key in ("width", "height")),
                        "INVALID_RASTER_SIZE")
                assets[name].update(width=meta["width"], height=meta["height"])
    require(assets.keys() == status["artifacts"].keys(), "UNBOUND_ARTIFACT")
    thumb = status["channels"]["thumbnail"]
    sns = channels["sns"]
    require(thumb["status"] == sns["status"] and thumb["files"] ==
            (["app-512.jpg"] if sns["status"] == "rendered" else []), "THUMBNAIL_STATUS_MISMATCH")
    channels["thumbnail"] = {"status": thumb["status"], "attempt": sns["attempt"]}
    if "app-512.jpg" in assets:
        manifest = status["artifacts"]["app-512.jpg"]
        require((manifest["width"], manifest["height"], manifest["derived_from_sha256"]) ==
                (512, 512, assets["final.png"]["sha256"]), "THUMBNAIL_PROVENANCE_MISMATCH")
        assets["app-512.jpg"]["derived_from_sha256"] = manifest["derived_from_sha256"]
    states = {channels[name]["status"] for name in FILES}
    if len(states) == 1:
        aggregate = next(iter(states))
    else:
        precedence = ("cancel_requested", "running", "pending", "rendered",
                      "interrupted", "failed", "hold", "cancelled")
        aggregate = next(state for state in precedence if state in states)
        if aggregate == "rendered":
            aggregate = "partial"
    require(status["status"] == aggregate and status["published"] is False, "INVALID_AGGREGATE_STATE")
    return {"binding": dispatch.__dict__.copy(), "image_status": aggregate, "channels": channels,
            "needs_reconciliation": "interrupted" in states,
            "assets": assets, "storage_confirmation": "not_observed"}


def verify_bytes(asset, body, *, content_type, content_length):
    """Check authenticated Image or later R2 GET bytes against the same receipt."""
    require((content_type, content_length, len(body), digest(body)) ==
            (asset["content_type"], asset["byte_length"], asset["byte_length"], asset["sha256"]),
            "FILE_INTEGRITY_MISMATCH")
    if content_type not in {"image/jpeg", "image/png"}:
        return
    expected_format = "JPEG" if content_type == "image/jpeg" else "PNG"
    with Image.open(BytesIO(body)) as image:
        require(image.format == expected_format and image.size == (asset["width"], asset["height"]),
                "RASTER_CONTRACT_MISMATCH")
        image.load()


def check_content_handoff(dispatch, status, handoff, owner):
    """Match Image labels and business data to the current dispatch, never call /post."""
    require((status["job_id"], status["revision"], status["owner_sha256"]) ==
            (dispatch.image_job_id, dispatch.image_revision, dispatch.owner_sha256) and
            json_digest(owner) == dispatch.owner_sha256 and
            (handoff["job_id"], handoff["revision"], handoff["status"], handoff["product"],
             handoff["business"], handoff["design_brief"]) ==
            (dispatch.image_job_id, dispatch.image_revision, status["status"], owner["product"],
             owner["business"], owner.get("design_brief")), "STALE_CONTENT_HANDOFF")
    for channel in FILES:
        labels = handoff["channels"][channel]
        report = status["channels"][channel]
        require(labels["status"] == report["status"], "CONTENT_CHANNEL_MISMATCH")
        if report["status"] == "rendered":
            keys = ("copy", "concept") if channel == "sns" else ("copy", "concept", "alt", "design")
            require(all(labels[key] == report[key] for key in keys)
                    and labels["copy_scope"] == "original_engine_label"
                    and labels["artifacts"] == {name: status["artifacts"][name] for name in report["files"]},
                    "CONTENT_CHANNEL_MISMATCH")
    sns = handoff["channels"]["sns"]
    eligible = status["artifacts"].get("final.png", {}).get("byte_length", POST_LIMIT + 1) <= POST_LIMIT
    reason = "BRIEF_REQUIRED" if owner.get("design_brief") is None else "BRIEF_REQUIRES_BACKEND_VALIDATION"
    require(sns["post_image_eligible"] is eligible and handoff["post_ready"] is False
            and handoff["post_block_reason"] == reason,
            "INVALID_POST_ELIGIBILITY")
    return {"image_size_eligible": eligible, "post_ready": False,
            "reason": reason}
