"""Offline Gemini preflight and integration checks. Never calls a real model."""
import argparse
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def config_errors(env):
    errors = []
    for name, required in (("CSGUARD_JUDGE_MODE", "llm"), ("LLM_PROVIDER", "gemini")):
        if env.get(name, "").lower() != required:
            errors.append(f"{name} must be {required}")
    for name in ("CSGUARD_API_KEY", "LLM_API_KEY", "LLM_MODEL"):
        if not env.get(name, "").strip():
            errors.append(f"{name} is missing")
    for name, parse in (("LLM_DAILY_CALL_LIMIT", int), ("LLM_MIN_INTERVAL_SECONDS", float)):
        try:
            value = parse(env.get(name) or "0")
            if value < 0 or not math.isfinite(value):
                raise ValueError
        except (ValueError, OverflowError):
            errors.append(f"{name} must be a finite nonnegative {parse.__name__}")
    return errors


def preflight():
    sys.path.insert(0, str(ROOT / "backend"))
    import httpx
    from app.adapters.llm.factory import load_dotenv

    try:
        load_dotenv()
    except (OSError, UnicodeError):
        print("FAIL: cannot read .env as UTF-8")
        return 1
    errors = config_errors(os.environ)
    try:
        # Build the same proxy transports as the adapter, without sending a request.
        with httpx.Client():
            pass
    except ImportError:
        errors.append("Missing HTTPX transport dependency. Install requirements.txt")
    except (ValueError, OSError, httpx.InvalidURL):
        errors.append("Check HTTP proxy and certificate settings")
    for error in errors:
        print("FAIL:", error)
    if errors:
        return 1
    if not int(os.getenv("LLM_DAILY_CALL_LIMIT") or "0"):
        print("WARNING: no daily call limit configured")
    print("PASS: local settings only. Credentials, model access and quota are unverified.")
    return 0


def offline():
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("LLM_", "CSGUARD_", "PYTEST_"))
           and k not in {"DATABASE_URL", "AGENT_BASE_URL"}}
    env.update(DATABASE_URL="memory", CSGUARD_JUDGE_MODE="rule")
    print("OFFLINE: simulated Gemini HTTP responses, no live quota used.", flush=True)
    with tempfile.TemporaryDirectory(prefix="csguard-gemini-") as tmp:
        return subprocess.call([
            sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "--basetemp", str(Path(tmp) / "pytest"),
            "tests/test_judge_modes.py::test_gemini_report_offline",
            "tests/test_judge_modes.py::test_only_adapter_retries",
            "tests/test_judge_modes.py::test_background_retry_recovers_without_replaying_chat",
        ], cwd=ROOT, env=env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-env", action="store_true",
                        help="Validate local settings instead of running the offline tests")
    sys.exit(preflight() if parser.parse_args().check_env else offline())
