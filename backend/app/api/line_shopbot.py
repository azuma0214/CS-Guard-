"""Opt-in LINE demo. Run as one worker with the repository root on sys.path."""

import hmac
import os
from pathlib import Path
from threading import Lock

import httpx

from app.adapters.llm.factory import load_dotenv
from app.api.line_webhook import create_line_app
from app.config import load_orders
from app.models import ChatRequest, Message
from shopbot.engine import ShopBot

NOTICE = "請只使用虛構訂單，勿輸入真實個資。"
REPLY_URL = "https://api.line.me/v2/bot/message/reply"


def build(secret, token, invite, path, *, transport=None, **limits):
    if not secret.strip() or not token.strip() or len(invite.strip()) < 16:
        raise ValueError("Missing LINE credentials or invalid demo invite")
    bot = ShopBot(load_orders())
    members = set()
    locks = [Lock() for _ in range(32)]

    def is_invite(msg):
        return hmac.compare_digest(msg.text.strip().encode(), invite.encode())

    def admit(msg):
        return is_invite(msg) or msg.user_key in members

    def reply(msg):
        with locks[int(msg.user_key[:2], 16) % len(locks)]:
            joining = is_invite(msg)
            if joining:
                text = "已加入 ShopBot 展示。" + NOTICE
            else:
                result = bot.chat(
                    ChatRequest(session_id=msg.user_key, burst=[Message(text=msg.text)])
                )
                answer = "\n".join(r.text for r in result.replies).strip()
                text = (answer or "請再描述一次您的問題。")[:2400] + "\n" + NOTICE
            with httpx.Client(
                transport=transport, timeout=5, trust_env=False
            ) as client:
                response = client.post(
                    REPLY_URL,
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "replyToken": msg.reply_token,
                        "messages": [{"type": "text", "text": text}],
                    },
                )
                response.raise_for_status()
            if joining:
                members.add(msg.user_key)

    return create_line_app(secret, path, reply, admit=admit, **limits)


def create_from_env():
    load_dotenv()
    if os.getenv("LINE_LIVE") != "1" or os.getenv("LINE_DRY_RUN", "0") != "0":
        raise ValueError("Live LINE demo disabled")
    return build(
        os.getenv("LINE_CHANNEL_SECRET", "").strip(),
        os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip(),
        os.getenv("LINE_DEMO_INVITE", "").strip(),
        Path(os.getenv("LINE_STATE_DIR", ".")) / "line-live.sqlite",
        daily=int(os.getenv("LINE_DAILY_LIMIT", "100")),
        per_minute=int(os.getenv("LINE_PER_USER_PER_MINUTE", "5")),
    )
