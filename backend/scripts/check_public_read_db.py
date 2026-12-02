"""Explicit read-only restricted-login check; never apply migrations or seed."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import load_database_settings
from app.core.database import close_database, open_database
from app.security.public_read_db import (DEVELOPMENT_PROJECT_REF, audit_public_reader,
    matches_development_project, verify_fixture_visibility)


async def check(*, fixtures: bool, env_file: Path | None = None) -> int:
    settings = load_database_settings(env_file=env_file) if env_file is not None else load_database_settings()
    if not matches_development_project(settings):
        print(json.dumps({"status": "failed", "findings": ["DEVELOPMENT_PROJECT_MISMATCH"]}))
        return 1
    pool = await open_database(settings)
    try:
        async with pool.acquire(timeout=settings.connect_timeout) as connection:
            async with connection.transaction(isolation="repeatable_read", readonly=True):
                result = await audit_public_reader(connection)
                if not result.passed:
                    print(json.dumps({"status": "failed", "findings": result.findings}))
                    return 1
                if fixtures:
                    await verify_fixture_visibility(connection)
        print(json.dumps({"status": "passed", "metadata_preflight": True, "fixture_checks": fixtures,
                          "complete_rls_validation": False}))
        return 0
    finally:
        await close_database(pool, settings.connect_timeout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-ref", required=True, choices=[DEVELOPMENT_PROJECT_REF])
    parser.add_argument("--verify-fixtures", action="store_true")
    parser.add_argument("--env-file", type=Path, help="Separate ignored restricted-login configuration file")
    args = parser.parse_args()
    try:
        return asyncio.run(check(fixtures=args.verify_fixtures, env_file=args.env_file))
    except KeyboardInterrupt:
        return 130
    except Exception:
        # Driver/configuration errors may contain credentials, SQL or user data.
        print(json.dumps({"status": "failed", "findings": ["DATABASE_VERIFICATION_FAILED"]}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
