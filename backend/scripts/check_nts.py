"""Explicit NTS connectivity check with all-zero synthetic input, no personal data."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import ROOT_ENV_FILE, ConfigurationError, load_nts_settings
from app.services.nts import BusinessState, NtsClient, NtsServiceError


async def check(env_file: Path | None, *, validation=False):
    async with NtsClient(load_nts_settings(env_file)) as client:
        result = await client.status("0000000000")
        if result.state is not BusinessState.UNREGISTERED:
            raise NtsServiceError("NTS_INVALID_RESPONSE")
        if validation:
            result = await client.validate("0000000000", "20000101", "SYNTHETIC TEST")
            if result.matched:
                raise NtsServiceError("NTS_INVALID_RESPONSE")
    return {"status": "passed", "synthetic_status_checked": True,
            "synthetic_validation_checked": validation, "personal_data_used": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT_ENV_FILE)
    parser.add_argument("--process-env-only", action="store_true")
    parser.add_argument("--check-validation", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(check(None if args.process_env_only else args.env_file, validation=args.check_validation))
        print(json.dumps(result))
        return 0
    except ConfigurationError:
        code = "NTS_CONFIGURATION_ERROR"
    except NtsServiceError as error:
        code = error.code
    except KeyboardInterrupt:
        return 130
    except Exception:
        code = "NTS_CHECK_FAILED"
    print(json.dumps({"status": "failed", "code": code}))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
