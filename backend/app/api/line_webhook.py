"""Standalone LINE ingress. No public routes on the platform API."""

import base64
import hmac
import json
import os
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request, Response
from starlette.concurrency import run_in_threadpool

from app.adapters.llm.factory import load_dotenv
from app.config import ROOT


@dataclass(frozen=True)
class LineMessage:
    event_key: str
    user_key: str
    text: str = field(repr=False)
    reply_token: str = field(repr=False)
    kind: str = "text"
    received_ms: int = 0


def _messages(body, secret):
    def key(kind, value):
        return hmac.digest(secret, (kind + value).encode(), "sha256").hex()

    def required(obj, name):
        value = obj[name]
        if not isinstance(value, str) or not value:
            raise ValueError
        return value

    events = json.loads(body.decode("utf-8"))["events"]
    if not isinstance(events, list):
        raise ValueError
    for e in events:
        if required(e, "type") != "message" or e.get("mode", "active") != "active":
            continue
        source = e["source"]
        if required(source, "type") != "user":
            continue
        kind = required(e["message"], "type")
        if kind not in ("text", "image", "sticker"):
            continue
        stamp = e.get("timestamp", int(time.time() * 1000))
        if type(stamp) is not int or not 0 < stamp < 4102444800000:
            raise ValueError
        yield LineMessage(
            key("event:", required(e, "webhookEventId")),
            key("user:", required(source, "userId")),
            required(e["message"], "text") if kind == "text" else "",
            required(e, "replyToken"),
            kind,
            stamp,
        )


def _reserve(db, msg, now, per_minute, daily):
    db.execute("BEGIN IMMEDIATE")
    with db:
        ts = int(now())
        midnight = (ts + 28800) // 86400 * 86400 - 28800
        db.execute("DELETE FROM receipts WHERE ts<=?", (ts - 172800,))
        if (
            db.execute(
                "SELECT count(*) FROM receipts WHERE ts>=?", (midnight,)
            ).fetchone()[0]
            >= daily
        ):
            return False
        if (
            db.execute(
                "SELECT count(*) FROM receipts WHERE user_key=? AND ts>?",
                (msg.user_key, ts - 60),
            ).fetchone()[0]
            >= per_minute
        ):
            return False
        return (
            db.execute(
                "INSERT OR IGNORE INTO receipts VALUES(?,?,?)",
                (msg.event_key, msg.user_key, ts),
            ).rowcount
            == 1
        )


def create_line_app(
    secret: str,
    path: Path,
    handler: Callable[[LineMessage], None] | None = None,
    *,
    admit: Callable[[LineMessage], bool] | None = None,
    lifespan=None,
    per_minute=20,
    daily=300,
    clock=time.time,
):
    if per_minute < 1 or daily < 1:
        raise ValueError("LINE limits must be positive")
    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    signing_key = secret.strip().encode()

    def deliver(messages):
        with closing(sqlite3.connect(path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS receipts(event_key TEXT PRIMARY KEY,user_key TEXT,ts INTEGER)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS receipts_ts ON receipts(ts)")
            db.execute(
                "CREATE INDEX IF NOT EXISTS receipts_user ON receipts(user_key,ts)"
            )
            for msg in messages:
                if admit is not None and not admit(msg):
                    continue
                if not _reserve(db, msg, clock, per_minute, daily):
                    continue
                try:
                    handler(msg)
                except Exception:
                    with db:
                        db.execute(
                            "DELETE FROM receipts WHERE event_key=?", (msg.event_key,)
                        )
                    raise

    @app.post("/line/webhook")
    async def webhook(request: Request):
        if not signing_key:
            return Response(status_code=503)
        signatures = request.headers.getlist("x-line-signature")
        if len(signatures) != 1:
            return Response(status_code=401)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 1024 * 1024:
                return Response(status_code=413)
            body.extend(chunk)
        expected = base64.b64encode(hmac.digest(signing_key, body, "sha256"))
        if not hmac.compare_digest(expected, signatures[0].encode()):
            return Response(status_code=401)
        try:
            messages = list(_messages(body, signing_key))
        except (ValueError, KeyError, TypeError, RecursionError):
            return Response(status_code=400)
        if messages:
            if handler is None:
                return Response(status_code=503)
            try:
                await run_in_threadpool(deliver, messages)
            except Exception:
                # Never log handler exceptions containing message text or tokens.
                return Response(status_code=503)
        return Response(status_code=200)

    return app


def create_from_env():
    load_dotenv()
    dry_run = os.getenv("LINE_DRY_RUN") == "1"
    return create_line_app(
        os.getenv("LINE_CHANNEL_SECRET", ""),
        ROOT / ("line-dry.sqlite" if dry_run else "line.sqlite"),
        (lambda msg: None) if dry_run else None,
        per_minute=int(os.getenv("LINE_PER_USER_PER_MINUTE", "20")),
        daily=int(os.getenv("LINE_DAILY_LIMIT", "300")),
    )
