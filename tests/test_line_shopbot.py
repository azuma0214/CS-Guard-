import base64
import hmac
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from app.api import line_shopbot as bridge


def post(client, n, text, user="tester"):
    raw = json.dumps(
        {
            "events": [
                {
                    "type": "message",
                    "source": {"type": "user", "userId": user},
                    "message": {"type": "text", "text": text},
                    "replyToken": f"token-{n}",
                    "webhookEventId": str(n),
                }
            ]
        }
    ).encode()
    sig = base64.b64encode(hmac.digest(b"test-key", raw, "sha256")).decode()
    return client.post(
        "/line/webhook", content=raw, headers={"x-line-signature": sig}
    ).status_code


def test_shopbot_reply(tmp_path):
    requests = []

    def transport(req):
        requests.append(req)
        return httpx.Response(200, json={})

    code = "test-only-invite"
    app = bridge.build(
        "test-key",
        "test-token",
        code,
        tmp_path / "line.sqlite",
        transport=httpx.MockTransport(transport),
        daily=2,
    )
    with TestClient(app) as c:
        assert post(c, 1, "你好") == 200
        assert not requests
        assert post(c, 2, code) == 200
        assert post(c, 3, "我要退貨", "other") == 200
        assert post(c, 4, "我要退貨") == 200
        assert post(c, 4, "我要退貨") == 200
        assert post(c, 5, "你好") == 200
        assert len(requests) == 2
        assert "虛構" in json.loads(requests[0].content)["messages"][0]["text"]
        req = requests[1]
        assert (
            req.method == "POST"
            and str(req.url) == "https://api.line.me/v2/bot/message/reply"
        )
        assert req.headers["authorization"] == "Bearer test-token"
        payload = json.loads(req.content)
        assert payload["replyToken"] == "token-4"
        assert "訂單" in payload["messages"][0]["text"]
        assert all(
            code.encode() not in r.content and b"tester" not in r.content
            for r in requests
        )


@pytest.mark.parametrize(
    "values",
    [
        ("", "token", "test-only-invite"),
        ("key", "", "test-only-invite"),
        ("key", "token", "short"),
    ],
)
def test_closed(tmp_path, values):
    with pytest.raises(ValueError):
        bridge.build(*values, tmp_path / "line.sqlite")


def test_failed_admission(tmp_path):
    calls = []

    def transport(req):
        calls.append(req)
        return httpx.Response(503)

    app = bridge.build(
        "test-key",
        "test-token",
        "test-only-invite",
        tmp_path / "line.sqlite",
        transport=httpx.MockTransport(transport),
    )
    with TestClient(app) as c:
        assert post(c, 1, "test-only-invite") == 503
        assert post(c, 2, "我要退貨") == 200
        assert len(calls) == 1


def test_live_gate(monkeypatch):
    monkeypatch.setattr(bridge, "load_dotenv", lambda: None)
    for live, dry in [("0", "0"), ("1", "1")]:
        monkeypatch.setenv("LINE_LIVE", live)
        monkeypatch.setenv("LINE_DRY_RUN", dry)
        with pytest.raises(ValueError, match="disabled"):
            bridge.create_from_env()


def test_restart_requires_rejoin(tmp_path):
    calls = []

    def transport(req):
        calls.append(req)
        return httpx.Response(200, json={})

    def client():
        return TestClient(
            bridge.build(
                "test-key",
                "test-token",
                "test-only-invite",
                tmp_path / "line.sqlite",
                transport=httpx.MockTransport(transport),
            )
        )

    with client() as c:
        assert post(c, 1, "test-only-invite") == 200
    with client() as c:
        assert post(c, 2, "hello") == 200
        assert len(calls) == 1
        assert post(c, 3, "test-only-invite") == 200
        assert len(calls) == 2
