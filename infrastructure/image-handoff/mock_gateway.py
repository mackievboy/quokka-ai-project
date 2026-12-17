"""Add or remove the single Hanbit mock admission route in the development Gateway."""

import argparse
import fcntl
import os
from pathlib import Path
import subprocess


PROXY = "quokka-ngrok-health-proxy"
SIDECAR = "quokka-owner-api-mock-hanbit"
STORE = "d56ae23e-e339-59b0-b92a-9388c349e2a8"
UPSTREAM_ANCHOR = b"upstream quokka_owner_api {\n"
ROUTE_ANCHOR = b"  location ^~ /owner/ {\n"
UPSTREAM = b"""# BEGIN hanbit mock admission upstream
upstream quokka_owner_mock_hanbit {
    resolver 127.0.0.11 valid=5s ipv6=off;
    zone quokka_owner_mock_hanbit 64k;
    server quokka-owner-api-mock-hanbit:8002 resolve;
}
# END hanbit mock admission upstream

"""
ROUTE = f"""    # BEGIN hanbit mock admission route
    location = /owner/stores/{STORE}/ad-jobs {{
      proxy_pass http://quokka_owner_mock_hanbit;
    }}
    # END hanbit mock admission route
""".encode()


def docker(*args, check=True):
    return subprocess.run(["docker", *args], check=check)


def rewrite(current, apply):
    if apply:
        if (b"BEGIN hanbit mock admission " in current
                or current.count(UPSTREAM_ANCHOR) != 1 or current.count(ROUTE_ANCHOR) != 1):
            raise ValueError("Unexpected Gateway layout")
        return current.replace(UPSTREAM_ANCHOR, UPSTREAM + UPSTREAM_ANCHOR).replace(
            ROUTE_ANCHOR, ROUTE_ANCHOR + ROUTE)
    if b"BEGIN hanbit mock admission " not in current:
        return current
    if current.count(UPSTREAM) != 1 or current.count(ROUTE) != 1:
        raise ValueError("Mock Gateway blocks changed")
    return current.replace(UPSTREAM, b"").replace(ROUTE, b"")


def same_inode_write(config, data):
    # The running container bind-mounts this file, so preserve its inode.
    with config.open("r+b") as f:
        f.write(data)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("apply", "revert"))
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    applying = args.operation == "apply"
    with Path("/opt/quokka-image-handoff/shared-mock/gateway.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = args.config.read_bytes()
        new = rewrite(old, applying)
        if old != new:
            same_inode_write(args.config, new)
            try:
                docker("exec", PROXY, "nginx", "-t")
                docker("exec", PROXY, "nginx", "-s", "reload")
            except BaseException:
                if args.config.read_bytes() == new:
                    same_inode_write(args.config, old)
                raise
    if not applying:
        docker("stop", SIDECAR, check=False)


if __name__ == "__main__":
    main()
