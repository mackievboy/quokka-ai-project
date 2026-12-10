"""Verify the issuer from a container on the development Backend network."""

import http.client
import json
import socket
import ssl
import sys
from datetime import datetime, timezone
from uuid import uuid4

HOST = "r2-issuer"
PORT = 8443
PATH = "/internal/r2/temporary-credentials"


def check_tls_rejection(context, server_name, expected_code=None):
    try:
        with socket.create_connection((HOST, PORT), timeout=5) as connection:
            with context.wrap_socket(connection, server_hostname=server_name):
                pass
    except ssl.SSLCertVerificationError as error:
        if expected_code is None or error.verify_code == expected_code:
            return
        raise SystemExit(f"Unexpected certificate verification result: {error.verify_code}") from None
    raise SystemExit("Unexpectedly accepted an untrusted certificate or hostname")


def request(context, payload, bearer, expected):
    headers = {"Content-Type": "application/json"}
    if bearer is not None:
        headers["Authorization"] = f"Bearer {bearer}"
    connection = http.client.HTTPSConnection(HOST, PORT, context=context, timeout=5)
    try:
        connection.request("POST", PATH, json.dumps(payload), headers)
        response = connection.getresponse()
        print(f"Issuer HTTP {response.status}", flush=True)
        if response.status != expected or response.getheader("Cache-Control") != "no-store":
            raise SystemExit("Unexpected issuer HTTP status or cache header")
        return json.loads(response.read(4096))
    finally:
        connection.close()


def main():
    bearer = sys.stdin.readline().strip()
    ca_certificate = sys.stdin.read()
    if not bearer or not ca_certificate:
        raise SystemExit("Missing smoke-test Bearer or CA input")

    untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    check_tls_rejection(untrusted, HOST)
    context = ssl.create_default_context(cadata=ca_certificate)
    check_tls_rejection(context, "wrong-r2-issuer", expected_code=62)
    print("Untrusted CA and incorrect hostname rejected", flush=True)

    payload = {
        "store_id": str(uuid4()),
        "asset_id": str(uuid4()),
        "content_type": "image/jpeg",
        "purpose": "relay_read",
    }
    request(context, payload, None, 401)
    result = request(context, payload, bearer, 200)
    expected_key = f"stores/{payload['store_id']}/thumbnails/{payload['asset_id']}.jpg"
    expiry = (datetime.fromisoformat(result["expires_at"]) - datetime.now(timezone.utc)).total_seconds()
    if result["object_key"] != expected_key or not 110 <= expiry <= 120:
        raise SystemExit("Unexpected issuer object key or expiry")
    if not all(result.get(field) for field in ("access_key_id", "secret_access_key", "session_token")):
        raise SystemExit("Missing temporary credential fields")
    print("Internal issuer HTTPS and service authentication passed", flush=True)


if __name__ == "__main__":
    main()
