"""Local F14 platform. Starts neither the webhook nor ngrok."""

import os
import secrets
import shutil
import sys
import subprocess
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]


def main():
    node = shutil.which("node")
    if not node or not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("Install Node.js and build frontend first.")
    # Ephemeral keys never appear in arguments, the browser, or the project .env.
    os.environ.update(
        CSGUARD_ROOT=str(ROOT),
        CSGUARD_API_KEY=secrets.token_hex(32),
        LINE_ADMIN_KEY=secrets.token_hex(32),
        LINE_STATE_DIR=str(ROOT / "deploy/line"),
        CSGUARD_JUDGE_MODE="rule",
        DATABASE_URL="memory",
        AGENT_BASE_URL="",
        LLM_PROVIDER="mock",
    )
    sys.path.insert(0, str(ROOT / "backend"))
    from app.api.main import app

    class Monitor(uvicorn.Server):
        frontend = None

        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started:
                self.frontend = subprocess.Popen(
                    [node, "server.mjs"],
                    cwd=ROOT / "frontend",
                    env={**os.environ, "MODE": "live", "ROLE": "admin"},
                )

        async def on_tick(self, counter):
            if self.frontend is not None and self.frontend.poll() is not None:
                return True
            return await super().on_tick(counter)

    server = Monitor(
        uvicorn.Config(app, host="127.0.0.1", port=18000, access_log=False)
    )
    try:
        server.run()
    finally:
        if server.frontend is not None and server.frontend.poll() is None:
            server.frontend.terminate()
            server.frontend.wait()


if __name__ == "__main__":
    main()
