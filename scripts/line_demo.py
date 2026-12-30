"""Run one temporary LINE tunnel. No network activity without --start."""

import argparse
import asyncio
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from app.api.line_shopbot import build  # noqa: E402

FOLDER = ROOT / "deploy" / "line"
ENV = FOLDER / ".env"
HOST, PORT = "127.0.0.1", 18001
INVITE = "LINE_DEMO_INVITE"


def init(path):
    with path.open("x", encoding="utf8") as f:
        f.write(
            "NGROK_AUTHTOKEN=\nLINE_CHANNEL_SECRET=\nLINE_CHANNEL_ACCESS_TOKEN=\n"
            f"{INVITE}={secrets.token_urlsafe(18)}\n"
            "LINE_PER_USER_PER_MINUTE=20\nLINE_DAILY_LIMIT=300\nLINE_SCORE_DAILY_LIMIT=100\n"
        )


def settings(path):
    values = {}
    for row in path.read_text("utf-8-sig").splitlines():
        if not row.strip() or row.lstrip().startswith("#"):
            continue
        name, sep, value = row.partition("=")
        if not sep or name.strip() in values:
            raise ValueError("Invalid demo .env")
        values[name.strip()] = value.strip()
    return values


def rotate(path):
    values = settings(path)
    if INVITE not in values:
        raise ValueError("Missing invite field")
    rows = path.read_text("utf-8-sig").splitlines()
    replacement = f"{INVITE}={secrets.token_urlsafe(18)}"
    # Keep the temporary copy in the same ignored directory with an ignored name.
    temp = path.with_name(".env.rotate")
    with temp.open("x", encoding="utf8") as f:
        for row in rows:
            f.write(
                (replacement if row.partition("=")[0].strip() == INVITE else row) + "\n"
            )
    temp.replace(path)


def tunnel_args(exe):
    return [
        exe,
        "http",
        f"http://{HOST}:{PORT}",
        "--inspect=false",
        "--config",
        str(FOLDER / "ngrok.yml"),
    ]


def agent_env(token):
    keys = {
        "SYSTEMROOT",
        "HOME",
        "PATH",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "TEMP",
        "TMP",
        "WINDIR",
    }
    return {
        **{k: v for k, v in os.environ.items() if k.upper() in keys},
        "NGROK_AUTHTOKEN": token,
    }


async def run(app, exe, token, *, on_stop=None):
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=HOST,
            port=PORT,
            access_log=False,
            proxy_headers=False,
            log_level="warning",
        )
    )
    task = asyncio.create_task(server.serve())
    process = None
    try:
        while not server.started:
            if task.done():
                return await task
            await asyncio.sleep(0.05)
        process = subprocess.Popen(tunnel_args(exe), env=agent_env(token))
        print("LINE demo running. Press Ctrl+C to stop.")
        while not task.done() and process.poll() is None:
            await asyncio.sleep(0.25)
        if process.poll() not in (None, 0):
            raise SystemExit("ngrok stopped. Check account and agent configuration.")
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        server.should_exit = True
        try:
            await task
        finally:
            if process is not None and on_stop is not None:
                on_stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("init", "rotate", "start", "check"):
        action.add_argument("--" + name, action="store_true")
    parser.add_argument(
        "--shopbot", action="store_true", help="Only after the fixed reply test passes"
    )
    parser.add_argument(
        "--gemini", action="store_true", help="Use the pinned LINE judge with --shopbot"
    )
    args = parser.parse_args()
    if args.gemini and not args.shopbot:
        parser.error("--gemini requires --shopbot")
    if args.init:
        init(ENV)
        print("Created deploy/line/.env. Fill it locally.")
        return
    if args.rotate:
        rotate(ENV)
        print("Invite rotated.")
        return
    values = settings(ENV)
    for key in (
        "NGROK_AUTHTOKEN",
        "LINE_CHANNEL_SECRET",
        "LINE_CHANNEL_ACCESS_TOKEN",
        INVITE,
    ):
        if not values.get(key):
            raise SystemExit("Missing setting: " + key)
    mode = "shopbot" if args.shopbot else "stub"
    app = build(
        values["LINE_CHANNEL_SECRET"],
        values["LINE_CHANNEL_ACCESS_TOKEN"],
        values[INVITE],
        FOLDER / "line-live.sqlite",
        mode=mode,
        judge_mode="gemini" if args.gemini else "rule",
        score_limit=int(values.get("LINE_SCORE_DAILY_LIMIT", "100")),
        per_minute=int(values["LINE_PER_USER_PER_MINUTE"]),
        daily=int(values["LINE_DAILY_LIMIT"]),
    )
    if args.gemini:
        model, version, problem = app.state.gemini_status
        if args.check and problem:
            raise SystemExit(problem)
        if not problem:
            print("Gemini configuration:", model, version)
    exe = shutil.which("ngrok")
    if not exe:
        raise SystemExit("ngrok not installed or missing from PATH")
    print("Local settings present. Mode:", mode)
    if args.shopbot:
        print("LINE judge requested:", "gemini" if args.gemini else "rule")
    if args.start:

        def finish():
            rotate(ENV)
            print("Invite rotated.")

        asyncio.run(run(app, exe, values["NGROK_AUTHTOKEN"], on_stop=finish))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except FileExistsError:
        sys.exit("Existing file preserved. Check deploy/line/.env and .env.rotate.")
    except (OSError, ValueError, KeyError):
        sys.exit(
            "Check ngrok and deploy/line/.env. If stopped, rotate invite before reuse."
        )
