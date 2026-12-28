"""Launch the local rule-based API without changing the calling shell."""
import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def prepare(run_tests: bool) -> None:
    venv = ROOT / ".venv"
    exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not exe.is_file():
        if venv.exists():
            sys.exit("Incomplete .venv. Inspect it before creating a new environment.")
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    if Path(sys.prefix).resolve() != venv or sys.prefix == sys.base_prefix:
        if Path(sys.executable) == exe:
            sys.exit("Invalid .venv. Check pyvenv.cfg.")
        sys.exit(subprocess.call([str(exe), __file__, *sys.argv[1:]]))

    def run(module: str, *args: str) -> None:
        if subprocess.call([str(exe), "-m", module, *args]):
            sys.exit(f"{module} failed. Check the output above.")

    # pip splits PIP_FIND_LINKS on spaces, even for a single Windows path.
    wheels = os.getenv("PIP_FIND_LINKS")
    if wheels and " " in wheels and Path(wheels).is_dir():
        os.environ["PIP_FIND_LINKS"] = Path(wheels).resolve().as_uri()

    run("pip", "install", "--disable-pip-version-check", "--retries", "1",
        "--timeout", "15", "-q", "-r", "requirements.txt")
    run("pip", "check")
    from zoneinfo import ZoneInfo

    ZoneInfo("Asia/Taipei")
    ZoneInfo("America/Los_Angeles")
    if run_tests:
        run("pytest", "-q")


def launch(port: int, check_only: bool) -> None:
    import uvicorn

    sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
    os.environ.pop("AGENT_BASE_URL", None)
    os.environ["CSGUARD_JUDGE_MODE"] = "rule"
    storage = "memory" if check_only else "sqlite:///csguard-local.sqlite"
    os.environ["DATABASE_URL"] = storage
    if not os.getenv("CSGUARD_API_KEY", "").strip() and Path(".env").is_file():
        for line in Path(".env").read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == "CSGUARD_API_KEY":
                os.environ["CSGUARD_API_KEY"] = value.strip().strip("\"'")
                break
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError as exc:
            sys.exit(f"Cannot bind port {port}. Choose another -Port. {exc}")

    from app.api.main import app

    mode = "key required" if os.getenv("CSGUARD_API_KEY", "").strip() else "read only"
    print(f"Local ShopBot | rule | {storage} | {mode}", flush=True)
    if not check_only:
        print(f"http://127.0.0.1:{port}/docs | Ctrl+C to stop", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--run-tests", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    if sys.version_info < (3, 10):
        sys.exit("Install Python 3.10 or newer. Python 3.12 is recommended.")
    os.chdir(ROOT)
    prepare(args.run_tests)
    launch(args.port, args.check_only)
