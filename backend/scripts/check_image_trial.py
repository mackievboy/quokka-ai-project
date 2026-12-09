"""One explicit fixture submit -> status -> three verified files. No DB/R2 calls."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import ssl
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.image_client import ImageClient, ImageClientError, ImageClientSettings, _json

REQUEST_LIMIT = 8 * 1024 * 1024
STATES = {"pending", "running", "rendered", "partial", "hold", "failed", "interrupted", "cancelled", "cancel_requested"}


async def run_trial(client, job_id, payload, output, *, deadline_seconds, poll_seconds, query_only=False):
    """Caller supplies a private, previously absent directory and approved fixture."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    ledger = dict(job_id=job_id, store_scope=client.settings.store_scope,
                  source_sha256=payload["photo_sha256"], revision=1, receipts=[],
                  submit_outcome="not_sent", status="started", r2_uploaded=False,
                  owner_api_connected=False)

    def save():
        pending = output / ".receipt-pending"
        pending.write_text(json.dumps(ledger, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        pending.replace(output / "receipt.json")

    save()
    phase = "submit"
    try:
        async with asyncio.timeout(deadline_seconds):
            if query_only:
                ledger["submit_outcome"] = "query_only_no_post"
            else:
                try:
                    await client.submit(job_id, payload)
                    ledger["submit_outcome"] = "accepted"
                except ImageClientError as error:
                    if not error.outcome_unknown:
                        raise
                    ledger["submit_outcome"] = "unknown_query_same_job"
            save()
            phase = "status"
            while True:
                record = await client.status(job_id, source_sha256=payload["photo_sha256"])
                channels = record["channels"]
                ledger["observed_at"] = datetime.now(timezone.utc).isoformat()
                ledger["image_job_state"] = record.get("status") if record.get("status") in STATES else "unrecognized"
                ledger["channels"] = {name: {
                    "status": channels[name]["status"] if channels[name]["status"] in STATES else "unrecognized",
                    "attempt": channels["sns" if name == "thumbnail" else name]["attempt"]}
                    for name in ("sns", "landing", "thumbnail")}
                save()
                if all(channels.get(name, {}).get("status") == "rendered" for name in ("sns", "landing", "thumbnail")):
                    break
                if any(channels.get(name, {}).get("status") in {"failed", "hold", "cancelled", "interrupted"}
                       for name in ("sns", "landing", "thumbnail")):
                    raise ImageClientError("channel_not_rendered")
                await asyncio.sleep(poll_seconds)
            phase = "artifact"
            for channel, name in (("sns", "final.png"), ("landing", "landing.png"), ("thumbnail", "app-512.jpg")):
                attempt = channels["sns" if channel == "thumbnail" else channel]["attempt"]
                receipt = await client.artifact(job_id, channel, name, output / name,
                    source_sha256=payload["photo_sha256"], revision=1, attempt=attempt)
                ledger["receipts"].append(receipt)
                save()
            ledger["status"] = "verified_files_recovered"
            save()
            return ledger
    except BaseException as error:
        ledger["status"] = "incomplete"
        ledger["failed_phase"] = phase
        ledger["failure_kind"] = error.kind if isinstance(error, ImageClientError) else "deadline_or_local_failure"
        if phase == "submit" and ledger["submit_outcome"] == "not_sent":
            ledger["submit_outcome"] = ("rejected_or_not_sent" if isinstance(error, ImageClientError)
                                        and not error.outcome_unknown else "unknown_query_same_job")
        save()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--store-scope", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ca-cert", type=Path)
    parser.add_argument("--allow-loopback-http", action="store_true")
    parser.add_argument("--query-only", action="store_true", help="Recover the same job without any POST")
    parser.add_argument("--deadline-seconds", type=float, default=120)
    parser.add_argument("--poll-seconds", type=float, default=0.5)
    args = parser.parse_args()
    try:
        if not 0 < args.poll_seconds <= 10 or not 0 < args.deadline_seconds <= 600:
            raise ImageClientError("configuration")
        with args.request.open("rb") as source:
            body = source.read(REQUEST_LIMIT + 1)
        if len(body) > REQUEST_LIMIT:
            raise ImageClientError("invalid_input")
        payload = _json(body)
        if type(payload) is not dict or "photo_sha256" not in payload:
            raise ImageClientError("invalid_input")
        tls = ssl.create_default_context(cafile=str(args.ca_cert)) if args.ca_cert else None
        settings = ImageClientSettings(args.origin, args.store_scope,
            os.environ.get("PIPELINE_C_SERVICE_TOKEN", ""), 15, 2, REQUEST_LIMIT, 512 * 1024, 32 * 1024 * 1024,
            allow_loopback_http=args.allow_loopback_http, tls_context=tls)

        async def check():
            async with ImageClient(settings) as client:
                return await run_trial(client, args.job_id, payload, args.output,
                    deadline_seconds=args.deadline_seconds, poll_seconds=args.poll_seconds, query_only=args.query_only)

        result = asyncio.run(check())
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except ImageClientError as error:
        print(json.dumps(dict(status="incomplete", kind=error.kind, outcome_unknown=error.outcome_unknown)))
    except (OSError, ValueError, TypeError, KeyError, TimeoutError, RecursionError):
        print(json.dumps(dict(status="incomplete", kind="local_or_deadline_failure")))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
