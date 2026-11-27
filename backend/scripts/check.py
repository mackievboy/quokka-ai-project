"""Run backend checks from any working directory without external services."""

import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def main() -> int:
    if sys.version_info[:2] != (3, 12):
        print("Backend checks require Python 3.12.", file=sys.stderr)
        return 2
    checks = (
        ("Backend unit tests", [
            "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v",
        ]),
        ("ComfyUI mock regression", [
            "-m", "unittest", "discover", "-s", "tests/foodtruck-api-check",
            "-p", "test_main.py", "-v",
        ]),
        ("Installed dependency compatibility", ["-m", "pip", "check"]),
    )
    print(f"Python {sys.version.split()[0]}; backend checks only, no real DB/API calls.", flush=True)
    for label, arguments in checks:
        print(label, flush=True)
        result = subprocess.run([sys.executable, *arguments], cwd=BACKEND_DIR)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
