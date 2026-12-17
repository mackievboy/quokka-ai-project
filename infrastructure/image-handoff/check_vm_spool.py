"""Exercise the installed VM spool with synthetic files and a disposable response ledger."""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import NamedTemporaryFile, TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from sftp_mock_fixture import fixture
import sftp_mock_worker

INPUTS = {"issue-request.json", "submission.json", "brief-response.json", "window.json"}
COMPLETE = "handoff-complete.json"
RESULT = "issue-result.json"
ROOT = Path("/vm-spool")


def encode(value):
    return (json.dumps(value, sort_keys=True) + "\n").encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def publish(path, data):
    with NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as f:
        temp = Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(temp, path)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError("Conflicting published bytes") from None
    finally:
        temp.unlink()
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class MockPeer:
    def __init__(self, db_file):
        self.db_file = db_file
        with closing(sqlite3.connect(db_file)) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS mock_responses (
                request_id TEXT PRIMARY KEY,
                image_job_id TEXT NOT NULL UNIQUE,
                fingerprint TEXT NOT NULL,
                response BLOB NOT NULL
            )""")

    def recover(self, job_path, replies):
        marker = job_path / COMPLETE
        if not marker.exists():
            return False
        raw = marker.read_bytes()
        obj = json.loads(raw)
        if set(obj) != {"schema_version", "files"} or type(obj["schema_version"]) is not int or obj["schema_version"] != 1:
            raise ValueError("Invalid synthetic completion marker")
        if set(obj["files"]) != INPUTS or any(
            digest((job_path / name).read_bytes()) != sha for name, sha in obj["files"].items()
        ):
            raise ValueError("Input hash mismatch")
        request = json.loads((job_path / "issue-request.json").read_bytes())
        if (set(request) != {"request_id", "image_job_id", "mock_only"}
                or request["mock_only"] is not True or request["image_job_id"] != job_path.name):
            raise ValueError("Input identity mismatch")
        request_id, job_id = request["request_id"], request["image_job_id"]
        fingerprint = digest(raw)
        with closing(sqlite3.connect(self.db_file)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute(
                "SELECT image_job_id, fingerprint, response FROM mock_responses WHERE request_id=?",
                (request_id,),
            ).fetchone()
            if old:
                if old[:2] != (job_id, fingerprint):
                    raise ValueError("Conflicting request ID")
                response = old[2]
            else:
                response = encode({**request, "status": "mock_received"})
                conn.execute("INSERT INTO mock_responses VALUES (?, ?, ?, ?)",
                             (request_id, job_id, fingerprint, response))
        replies.mkdir(mode=0o700, exist_ok=True)
        publish(replies / RESULT, response)
        return True


class SpoolTests(unittest.TestCase):
    def setUp(self):
        def temp(parent):
            folder = TemporaryDirectory(prefix=".mock-", dir=parent)
            self.addCleanup(folder.cleanup)
            return Path(folder.name)

        self.outbox = temp(ROOT / "outbox")
        self.inbox = temp(ROOT / "inbox")
        self.dbfile = temp("/tmp") / "mock.sqlite"
        self.peer = MockPeer(self.dbfile)
        self.ids = {"request_id": str(uuid4()), "image_job_id": str(uuid4()), "mock_only": True}

    def inputs(self, parent, ids, *, variant="synthetic"):
        job = parent / ids["image_job_id"]
        job.mkdir(mode=0o700)
        inputs = {
            name: encode(ids if name == "issue-request.json" else {"fixture": variant})
            for name in INPUTS
        }
        for name, body in inputs.items():
            publish(job / name, body)
        marker = encode({"schema_version": 1, "files": {name: digest(body) for name, body in inputs.items()}})
        return job, marker

    def test_publish_receive_and_replay_after_response_loss(self):
        job, marker = self.inputs(self.outbox, self.ids)
        replies = self.inbox / job.name
        self.assertFalse(self.peer.recover(job, replies))
        self.assertFalse(replies.exists())
        publish(job / COMPLETE, marker)
        self.assertTrue(self.peer.recover(job, replies))
        response = (replies / RESULT).read_bytes()
        self.assertEqual(json.loads(response), {**self.ids, "status": "mock_received"})
        for f in (*job.iterdir(), *replies.iterdir()):
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertTrue(self.peer.recover(job, replies))
        (replies / RESULT).unlink()
        self.assertTrue(MockPeer(self.dbfile).recover(job, replies))
        self.assertEqual((replies / RESULT).read_bytes(), response)
        with closing(sqlite3.connect(self.dbfile)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM mock_responses").fetchone()[0], 1)

    def test_same_request_id_rejects_changed_input(self):
        job, marker = self.inputs(self.outbox, self.ids)
        replies = self.inbox / job.name
        publish(job / COMPLETE, marker)
        self.peer.recover(job, replies)
        other = self.outbox / "replay"
        other.mkdir(mode=0o700)
        changed, different_marker = self.inputs(other, self.ids, variant="changed")
        publish(changed / COMPLETE, different_marker)
        with self.assertRaisesRegex(ValueError, "Conflicting request ID"):
            self.peer.recover(changed, replies)

    def test_tampered_file_is_rejected(self):
        job, marker = self.inputs(self.outbox, self.ids)
        publish(job / COMPLETE, marker)
        (job / "submission.json").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Input hash mismatch"):
            self.peer.recover(job, self.inbox / job.name)

    def test_routed_fixture_uses_versioned_marker_and_mock_payload(self):
        store, scope = str(uuid4()), "synthetic-route"
        request_id, job_id = self.ids["request_id"], self.ids["image_job_id"]
        files = fixture(request_id, job_id, store_id=store, image_scope=scope)
        marker = json.loads(files.pop(COMPLETE))
        self.assertEqual(marker["schema_version"], 1)
        self.assertEqual(marker["files"], {name: digest(data) for name, data in files.items()})
        self.assertEqual(json.loads(files["issue-request.json"]), self.ids)
        self.assertEqual(json.loads(files["submission.json"]), {
            "store_id": store, "scope": scope, "fixture": "transport-only", "mock_only": True,
        })

    def test_worker_accepts_routed_admission_and_rejects_invalid_scope(self):
        backend_job = str(uuid4())
        store, scope = str(uuid4()), "synthetic-route"
        filename = backend_job + ".json"
        event = {**self.ids, "backend_job_id": backend_job, "store_id": store, "image_scope": scope}
        with patch.object(sftp_mock_worker, "read_file", return_value=encode(event)):
            request_id, job_id, routing = sftp_mock_worker.admission(filename)
            self.assertEqual((request_id, job_id), (self.ids["request_id"], self.ids["image_job_id"]))
            self.assertEqual(routing, {"store_id": store, "image_scope": scope})
        event["image_scope"] = "../wrong"
        with patch.object(sftp_mock_worker, "read_file", return_value=encode(event)):
            with self.assertRaisesRegex(ValueError, "Invalid synthetic Image scope"):
                sftp_mock_worker.admission(filename)


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main(verbosity=2)
