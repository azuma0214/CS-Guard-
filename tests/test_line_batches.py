"""Offline tests using real ShopBot and mocked LINE transport."""

import json
import time
from queue import Queue, Empty
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import line_shopbot as bridge
from shopbot.engine import ShopBot
from test_line_shopbot import post

CODE = "test-only-invite"


def client(tmp_path, replies, **options):
    def transport(req):
        assert req.method == "POST" and str(req.url) == bridge.REPLY_URL
        payload = json.loads(req.content)
        replies.put((payload["replyToken"], payload["messages"][0]["text"]))
        return httpx.Response(200)

    return TestClient(
        bridge.build(
            "test-key",
            "test-token",
            CODE,
            tmp_path / "line.sqlite",
            transport=httpx.MockTransport(transport),
            mode="shopbot",
            **options,
        )
    )


def test_three_seconds_from_last_message(tmp_path, monkeypatch):
    received = Queue()
    seen = []
    original = ShopBot.chat

    def record(self, req):
        seen.append(req)
        return original(self, req)

    monkeypatch.setattr(ShopBot, "chat", record)
    with client(tmp_path, received) as c:
        assert post(c, 1, CODE) == 200
        assert received.get(timeout=1) == ("token-1", bridge.WELCOME)
        assert post(c, 2, CODE) == 200
        start = time.monotonic()
        assert post(c, 3, "商品破損") == 200
        assert time.monotonic() - start < 1
        time.sleep(0.55)
        last = time.monotonic()
        assert post(c, 4, None, kind="image") == 200
        assert post(c, 3, "商品破損") == 200
        assert time.monotonic() - last < 1
        reply_token, text = received.get(timeout=5)
        assert 2.95 <= time.monotonic() - last < 5
        assert reply_token == "token-4" and "已收到" in text and "照片" in text
        assert bridge.NOTICE not in text
        assert len(seen) == 1
        first, last_msg = seen[0].burst
        assert first.text == "商品破損"
        assert last_msg.type == "image_marker" and "瑕疵" in last_msg.marker
        assert received.empty()


def test_silent_and_sticker(tmp_path):
    replies = Queue()
    with client(tmp_path, replies, delay=0.05) as c:
        post(c, 1, CODE)
        replies.get(timeout=1)
        post(c, 2, "我要退貨")
        assert replies.get(timeout=2)[0] == "token-2"
        post(c, 3, "謝謝")
        with pytest.raises(Empty):
            replies.get(timeout=0.25)
        post(c, 4, None, kind="sticker")
        with pytest.raises(Empty):
            replies.get(timeout=0.25)
        post(c, 5, "我的訂單何時出貨")
        post(c, 6, None, kind="sticker")
        assert replies.get(timeout=2)[0] == "token-6"


def test_independent_users_and_empty_bot_reply(tmp_path, monkeypatch):
    replies = Queue()
    started, release = Event(), Event()
    original = ShopBot.chat

    def chat(self, req):
        if req.burst[0].text == "slow":
            started.set()
            release.wait(3)
            from app.models import ChatResponse

            return ChatResponse(replies=[])
        return original(self, req)

    monkeypatch.setattr(ShopBot, "chat", chat)
    with client(tmp_path, replies, delay=0.05) as c:
        for n, user in enumerate(["alice", "bob"]):
            post(c, n, CODE, user)
            replies.get(timeout=1)
        post(c, 3, "slow", "alice")
        assert started.wait(1)
        try:
            post(c, 4, "我要退貨", "bob")
            assert replies.get(timeout=1)[0] == "token-4"
        finally:
            release.set()
    assert replies.empty()


def test_no_delivery_after_shutdown(tmp_path):
    replies = Queue()
    with client(tmp_path, replies) as c:
        post(c, 1, CODE)
        replies.get(timeout=1)
        post(c, 2, "我要退貨")
    assert replies.empty()
