"""Poll VM-local synthetic admissions, publish fixtures, then import mock SFTP replies."""

import argparse
from datetime import datetime, timezone
import json
import os
import pwd
import stat
from tempfile import TemporaryDirectory
import time
from uuid import UUID

from sftp_mock_fixture import JAIL, RELAY, VM, import_response, read_file, stage, unique_fields


QUEUE = VM / "mock-admissions"
PRODUCER_UID = 65532


def admission(file_name):
    job_id = str(UUID(file_name.removesuffix(".json")))
    if file_name != job_id + ".json":
        raise ValueError("Invalid admission filename")
    data = json.loads(read_file(QUEUE, file_name, PRODUCER_UID), object_pairs_hook=unique_fields)
    if set(data) != {"backend_job_id", "request_id", "image_job_id", "mock_only"} or (
        data["mock_only"] is not True or data["backend_job_id"] != job_id
    ):
        raise ValueError("Invalid synthetic admission")
    return str(UUID(data["request_id"])), str(UUID(data["image_job_id"]))


def prepare_inbox(job_id):
    relay = pwd.getpwnam(RELAY)
    path = JAIL / "inbox" / job_id
    try:
        info = path.lstat()
    except FileNotFoundError:
        with TemporaryDirectory(prefix=".pending-", dir=path.parent) as temp:
            candidate = os.path.join(temp, "response")
            os.mkdir(candidate, mode=0o300)
            os.chown(candidate, relay.pw_uid, relay.pw_gid)
            os.rename(candidate, path)
        info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != relay.pw_uid
            or info.st_gid != relay.pw_gid or stat.S_IMODE(info.st_mode) != 0o300):
        raise ValueError("Unexpected synthetic response directory")


def relay_once(until):
    for candidate in sorted(QUEUE.glob("*.json")):
        if datetime.now(timezone.utc) >= until:
            return
        try:
            request_id, job_id = admission(candidate.name)
            if (VM / "inbox" / job_id / "issue-result.json").is_file():
                continue
            prepare_inbox(job_id)
            marker = JAIL / "outbox" / job_id / "handoff-complete.json"
            if not marker.is_file():
                stage(request_id, job_id)
                print(f"mock_request_published image_job_id={job_id}", flush=True)
            try:
                status = import_response(request_id, job_id)
            except FileNotFoundError:
                continue
            print(f"{status} image_job_id={job_id}", flush=True)
        except (OSError, ValueError, TypeError):
            print("mock_handoff_deferred", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--until", required=True, type=datetime.fromisoformat)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if os.getuid() != 0 or args.until.utcoffset() is None:
        parser.error("An operator and a timezone-aware deadline are required")
    os.umask(0o077)
    print("mock_handoff_worker_started", flush=True)
    while datetime.now(timezone.utc) < args.until:
        relay_once(args.until)
        if args.once:
            return
        time.sleep(2)


if __name__ == "__main__":
    main()
