"""Single-worker LINE demo. Only admitted messages enter the in-memory queue."""

import asyncio
import hmac
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock

import httpx
from anyio import CapacityLimiter, from_thread, to_thread
from starlette.concurrency import run_in_threadpool

from app.adapters.llm.factory import load_dotenv
from app.api.line_webhook import create_line_app
from app.config import load_orders
from app.core.line_review import TAIPEI, Exchange, LineReview
from app.models import BotConfig, ChatContext, ChatRequest, Message

NOTICE = "請只使用虛構訂單，勿輸入真實個資。"
WELCOME = "通關成功！" + NOTICE
STUB = "已收到訊息，LINE 連線測試成功。"
REPLY_URL = "https://api.line.me/v2/bot/message/reply"


def _convert(msg):
    if msg.kind == "image":
        return Message(type="image_marker", marker="瑕疵品照片")
    return Message(text="謝謝" if msg.kind == "sticker" else msg.text)


def build(
    secret,
    token,
    invite,
    path,
    *,
    mode="stub",
    transport=None,
    delay=3.0,
    review=None,
    score_limit=100,
    judge_mode="rule",
    **limits,
):
    if not secret.strip() or not token.strip() or len(invite.strip()) < 16:
        raise ValueError("Missing LINE credentials or invalid demo invite")
    if mode not in ("stub", "shopbot"):
        raise ValueError("Invalid LINE reply mode")
    if judge_mode not in ("rule", "gemini"):
        raise ValueError("Invalid LINE judge mode")
    judge = None
    if mode == "shopbot":
        from shopbot.engine import ShopBot

        if judge_mode == "gemini" and review is None:
            from app.core.line_gemini import LineGeminiJudge

            load_dotenv()
            judge = LineGeminiJudge(os.environ)
            if judge.problem:
                logging.getLogger(__name__).warning(judge.problem)

        orders = load_orders()
        review = review or LineReview(
            Path(path).with_name("line-review.sqlite"), score_limit, judge=judge
        )
        sessions = {}
    members = set()
    join_lock = Lock()
    pending = {}
    tasks = set()
    session_locks = {}
    scoring_locks = {}
    # Waiting on a paced Gemini request must not consume the webhook reply pool.
    scoring_pool = CapacityLimiter(1 if judge_mode == "gemini" else 4)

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

    def answer(user, burst, state):
        # A generation boundary invalidates old queued messages even after switching back.
        if state != review.state():
            return
        generation, defect = state
        if user not in sessions or sessions[user][0] != generation:
            sessions[user] = (
                generation,
                "LINE-" + secrets.token_hex(6),
                ShopBot(orders),
            )
        _, code, bot = sessions[user]
        stamp = datetime.fromtimestamp(burst[-1].received_ms / 1000, TAIPEI).isoformat()
        messages = [_convert(msg) for msg in burst]
        replies = []
        if not all(msg.kind == "sticker" for msg in burst):
            replies = bot.chat(
                ChatRequest(
                    session_id=code,
                    burst=messages,
                    config=BotConfig(defects=[] if defect == "off" else [defect]),
                    context=ChatContext(received_at=stamp),
                )
            ).replies
        text = "\n".join(r.text.strip() for r in replies if r.text.strip())[:2400]
        if review.state() != state:
            return
        if text:
            send(burst[-1].reply_token, text)
        question = "\n".join(
            msg.text if msg.kind == "text" else f"[{msg.kind}]" for msg in burst
        )
        return code, Exchange(question, text, stamp, any(r.handoff for r in replies))

    async def flush(user, burst, state):
        async with session_locks.setdefault(user, asyncio.Lock()):
            try:
                result = await run_in_threadpool(answer, user, burst, state)
            except Exception:
                logging.getLogger(__name__).warning("LINE batch delivery failed")
                return
        # Never hold the reply lock while grading. Keep history ordered per conversation.
        if result:
            code, turn = result
            async with scoring_locks.setdefault(code, asyncio.Lock()):
                try:
                    await to_thread.run_sync(
                        review.record, code, state, turn, limiter=scoring_pool
                    )
                except Exception:
                    logging.getLogger(__name__).warning("LINE review storage failed")

    def due(user):
        _, burst, state = pending.pop(user)
        task = asyncio.create_task(flush(user, burst, state))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def enqueue(msg, state):
        user = msg.user_key
        timer, burst, old = pending.get(user, (None, [], state))
        if timer:
            timer.cancel()
        if old != state:
            burst = []
        burst.append(msg)
        pending[user] = (
            asyncio.get_running_loop().call_later(delay, due, user),
            burst,
            state,
        )

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            for timer, _, _ in pending.values():
                timer.cancel()
            pending.clear()
            if tasks:
                await asyncio.gather(*tasks)
            members.clear()
            session_locks.clear()
            scoring_locks.clear()
            if mode == "shopbot":
                sessions.clear()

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
            from_thread.run_sync(enqueue, msg, review.state())

    app = create_line_app(
        secret, path, reply, admit=admit, lifespan=lifespan, **limits
    )
    if judge is not None:
        app.state.gemini_status = (judge.model, judge.version, judge.problem)
    return app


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
        judge_mode=os.getenv("LINE_JUDGE_MODE", "rule"),
        score_limit=int(os.getenv("LINE_SCORE_DAILY_LIMIT", "100")),
        daily=int(os.getenv("LINE_DAILY_LIMIT", "300")),
        per_minute=int(os.getenv("LINE_PER_USER_PER_MINUTE", "20")),
    )
