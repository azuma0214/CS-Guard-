"""Single-worker LINE demo. Only admitted messages enter the in-memory queue."""

import asyncio
import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

import httpx
from anyio import from_thread
from starlette.concurrency import run_in_threadpool

from app.adapters.llm.factory import load_dotenv
from app.api.line_webhook import create_line_app
from app.config import load_orders
from app.models import ChatRequest, Message

NOTICE = "請只使用虛構訂單，勿輸入真實個資。"
WELCOME = "通關成功！" + NOTICE
STUB = "已收到訊息，LINE 連線測試成功。"
REPLY_URL = "https://api.line.me/v2/bot/message/reply"


def _convert(msg):
    if msg.kind == "image":
        return Message(type="image_marker", marker="瑕疵品照片")
    return Message(text="謝謝" if msg.kind == "sticker" else msg.text)


def build(
    secret, token, invite, path, *, mode="stub", transport=None, delay=3.0, **limits
):
    if not secret.strip() or not token.strip() or len(invite.strip()) < 16:
        raise ValueError("Missing LINE credentials or invalid demo invite")
    if mode not in ("stub", "shopbot"):
        raise ValueError("Invalid LINE reply mode")
    if mode == "shopbot":
        from shopbot.engine import ShopBot

        bot = ShopBot(load_orders())
    members = set()
    join_lock = Lock()
    pending = {}
    tasks = set()
    session_locks = {}

    def is_invite(msg):
        return msg.kind == "text" and hmac.compare_digest(
            msg.text.strip().encode(), invite.encode()
        )

    def admit(msg):
        return is_invite(msg) or msg.user_key in members

    def send(reply_token, text):
        with httpx.Client(transport=transport, timeout=5, trust_env=False) as client:
            response = client.post(
                REPLY_URL,
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "replyToken": reply_token,
                    "messages": [{"type": "text", "text": text}],
                },
            )
            response.raise_for_status()

    def answer(user, burst, reply_token):
        if all(msg.kind == "sticker" for msg in burst):
            return
        # The adapter has already grouped this turn. Keep all relative offsets at zero.
        result = bot.chat(
            ChatRequest(session_id=user, burst=[_convert(msg) for msg in burst])
        )
        text = "\n".join(r.text.strip() for r in result.replies if r.text.strip())
        if text:
            send(reply_token, text[:2400])

    async def flush(user, burst):
        async with session_locks.setdefault(user, asyncio.Lock()):
            try:
                await run_in_threadpool(answer, user, burst, burst[-1].reply_token)
            except Exception:
                # Already acknowledged. No retry with a possibly consumed replyToken.
                logging.getLogger(__name__).warning("LINE batch delivery failed")

    def due(user):
        _, burst = pending.pop(user)
        task = asyncio.create_task(flush(user, burst))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def enqueue(msg):
        # Only the ASGI event loop owns timers and pending lists.
        user = msg.user_key
        timer, burst = pending.get(user, (None, []))
        if timer:
            timer.cancel()
        burst.append(msg)
        pending[user] = (asyncio.get_running_loop().call_later(delay, due, user), burst)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            for timer, _ in pending.values():
                timer.cancel()
            pending.clear()
            if tasks:
                await asyncio.gather(*tasks)
            members.clear()
            session_locks.clear()

    def reply(msg):
        if is_invite(msg):
            with join_lock:
                if msg.user_key not in members:
                    send(msg.reply_token, WELCOME)
                    members.add(msg.user_key)
        elif mode == "stub":
            if msg.kind != "sticker":
                send(msg.reply_token, STUB)
        else:
            from_thread.run_sync(enqueue, msg)

    return create_line_app(
        secret, path, reply, admit=admit, lifespan=lifespan, **limits
    )


def create_from_env():
    load_dotenv()
    if os.getenv("LINE_LIVE") != "1" or os.getenv("LINE_DRY_RUN", "0") != "0":
        raise ValueError("Live LINE demo disabled")
    return build(
        os.getenv("LINE_CHANNEL_SECRET", "").strip(),
        os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip(),
        os.getenv("LINE_DEMO_INVITE", "").strip(),
        Path(os.getenv("LINE_STATE_DIR", ".")) / "line-live.sqlite",
        mode="shopbot",
        daily=int(os.getenv("LINE_DAILY_LIMIT", "300")),
        per_minute=int(os.getenv("LINE_PER_USER_PER_MINUTE", "20")),
    )
