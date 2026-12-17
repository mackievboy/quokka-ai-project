"""Stage a transport-only fixture or import its synthetic response on the VM."""

import argparse
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import stat
import tempfile
from uuid import UUID


VM = Path("/var/lib/quokka-image-handoff")
JAIL = Path("/var/lib/quokka-image-sftp")
RELAY = "quokka-image-sftp"
BACKEND = (1007, 1008)
MAX_RESPONSE = 64 * 1024


def encode(data):
    return (json.dumps(data, sort_keys=True) + "\n").encode()


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(parent, job_id, files, uid, gid, directory_mode, file_mode):
    with tempfile.TemporaryDirectory(prefix=".pending-", dir=parent) as temp:
        candidate = Path(temp) / "bundle"
        candidate.mkdir(mode=0o700)
        for name, data in files.items():
            with (candidate / name).open("xb") as f:
                f.write(data)
                os.fchown(f.fileno(), uid, gid)
                os.fchmod(f.fileno(), file_mode)
                f.flush()
                os.fsync(f.fileno())
        os.chown(candidate, uid, gid)
        candidate.chmod(directory_mode)
        sync_directory(candidate)
        candidate.rename(parent / job_id)
    sync_directory(parent)


def fixture(request_id, job_id, *, store_id=None, image_scope=None):
    identity = {"request_id": request_id, "image_job_id": job_id, "mock_only": True}
    submission = {"mock_only": True, "fixture": "transport-only"}
    if store_id is not None:
        submission.update(store_id=store_id, scope=image_scope)
    files = {
        "issue-request.json": encode(identity),
        "submission.json": encode(submission),
        "brief-response.json": encode({"mock_only": True, "fixture": "transport-only"}),
        "window.json": encode({"mock_only": True, "generation_enabled": False}),
    }
    files["handoff-complete.json"] = encode({
        "schema_version": 1, "files": {name: hashlib.sha256(body).hexdigest() for name, body in files.items()},
    })
    return files


def stage(request_id, job_id, *, store_id=None, image_scope=None):
    files = fixture(request_id, job_id, store_id=store_id, image_scope=image_scope)
    for parent, uid, gid, dir_mode, file_mode in (
        (VM / "outbox", *BACKEND, 0o700, 0o600),
        (JAIL / "outbox", 0, grp.getgrnam(RELAY).gr_gid, 0o550, 0o440),
    ):
        try:
            publish(parent, job_id, files, uid, gid, dir_mode, file_mode)
        except OSError:
            if not all(read_file(parent / job_id, name, uid) == body for name, body in files.items()):
                raise ValueError("Existing fixture conflicts with this request") from None


def read_file(folder, name, uid):
    parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(parent).st_uid != uid:
            raise ValueError("Unexpected directory owner")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as f:
            before = os.fstat(f.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != uid
                    or before.st_nlink != 1 or not 0 < before.st_size <= MAX_RESPONSE):
                raise ValueError("Unexpected uploaded file")
            data = f.read(MAX_RESPONSE + 1)
            after = os.fstat(f.fileno())
            if (len(data) != before.st_size or before.st_ctime_ns != after.st_ctime_ns
                    or before.st_mtime_ns != after.st_mtime_ns):
                raise ValueError("Upload changed while reading")
            return data
    finally:
        os.close(parent)


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate response fields")
    return result


def import_response(request_id, job_id):
    expected = {"request_id": request_id, "image_job_id": job_id, "mock_only": True}
    source = read_file(VM / "outbox" / job_id, "issue-request.json", BACKEND[0])
    if json.loads(source, object_pairs_hook=unique_fields) != expected:
        raise ValueError("Request is not a matching test fixture")
    body = read_file(JAIL / "inbox" / job_id, "issue-result.json", pwd.getpwnam(RELAY).pw_uid)
    data = json.loads(body, object_pairs_hook=unique_fields)
    if data != {**expected, "status": "mock_received"} or data.get("mock_only") is not True:
        raise ValueError("Response is not a matching test fixture")
    try:
        publish(VM / "inbox", job_id, {"issue-result.json": body}, *BACKEND, 0o700, 0o600)
    except OSError:
        if read_file(VM / "inbox" / job_id, "issue-result.json", BACKEND[0]) != body:
            raise
        return "mock_already_imported"
    return "mock_imported"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("stage", "import-response"))
    parser.add_argument("request_id", type=UUID)
    parser.add_argument("image_job_id", type=UUID)
    args = parser.parse_args()
    if os.getuid() != 0:
        parser.error("Use the VM operator account with sudo.")
    os.umask(0o077)
    request, job = str(args.request_id), str(args.image_job_id)
    if args.operation == "stage":
        stage(request, job)
        print("mock_staged")
    else:
        print(import_response(request, job))


if __name__ == "__main__":
    main()
