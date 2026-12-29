import base64
import hmac
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.api.line_webhook import create_line_app

SECRET = "offline-test"
URL = "/line/webhook"


def event(n, user="fictional-user"):
    return {
        "type": "message",
        "webhookEventId": f"event-{n}",
        "source": {"type": "user", "userId": user},
        "message": {"type": "text", "text": "虛構訂單"},
        "replyToken": "fictional-token",
    }


def send(client, *events, raw=None):
    body = (
        raw
        if raw is not None
        else json.dumps({"events": events}, ensure_ascii=False).encode()
    )
    sig = base64.b64encode(hmac.digest(SECRET.encode(), body, "sha256")).decode()
    return client.post(URL, content=body, headers={"X-Line-Signature": sig}).status_code


@pytest.fixture
def db(tmp_path):
    return tmp_path / "line.sqlite"


def test_signature_before_json(db):
    client = TestClient(create_line_app(SECRET, db, lambda m: None))
    assert client.post(URL, content=b"{").status_code == 401
    sig = base64.b64encode(
        hmac.digest(SECRET.encode(), b'{"events":[]}', "sha256")
    ).decode()
    assert (
        client.post(
            URL, content=b'{"events": []}', headers={"x-line-signature": sig}
        ).status_code
        == 401
    )
    assert send(client, raw=b"{") == 400
    assert send(client) == 200
    assert send(client, event(1), {"type": "message"}) == 400
    assert not db.exists()


def test_disabled(db):
    assert send(TestClient(create_line_app("", db))) == 503
    app = TestClient(create_line_app(SECRET, db))
    assert send(app) == 200
    assert send(app, event(1)) == 503
    assert not db.exists()


def test_limits_restart_and_privacy(db):
    seen = []
    now = [16 * 3600 - 61]

    def client():
        return TestClient(
            create_line_app(
                SECRET, db, seen.append, per_minute=1, daily=3, clock=lambda: now[0]
            )
        )

    c = client()
    assert (
        send(
            c,
            {"type": "follow"},
            dict(event(0), source={"type": "group"}),
            event(1),
            event(2),
            event(3, "another"),
        )
        == 200
    )
    assert len(seen) == 2
    now[0] += 60
    assert send(client(), event(1), event(4), event(5, "another")) == 200
    assert len(seen) == 3
    now[0] += 1
    assert send(c, event(6, "third")) == 200
    assert len(seen) == 4
    assert seen[0].user_key == seen[2].user_key != seen[1].user_key
    assert seen[0].text == "虛構訂單"
    for value in ("fictional-user", "fictional-token", "虛構訂單", "event-1", SECRET):
        assert value.encode() not in db.read_bytes()
        assert value not in repr(seen)


def test_concurrent_limit(db):
    seen = []
    c = TestClient(
        create_line_app(SECRET, db, seen.append, per_minute=2, clock=lambda: 100)
    )
    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(lambda i: send(c, event(i)), range(10))) == [200] * 10
    assert len(seen) == 2


def test_retry(db):
    seen = []

    def handler(msg):
        seen.append(msg.event_key)
        if len(seen) == 2:
            raise RuntimeError("private")

    c = TestClient(create_line_app(SECRET, db, handler))
    assert send(c, event(1), event(2)) == 503
    assert send(c, event(1), event(2)) == 200
    assert seen[0] != seen[1] == seen[2]


def test_invalid_limit(db):
    with pytest.raises(ValueError):
        create_line_app(SECRET, db, daily=0)


def test_environment_dry_run(tmp_path, monkeypatch):
    from app.api import line_webhook

    monkeypatch.setattr(line_webhook, "ROOT", tmp_path)
    monkeypatch.setattr(line_webhook, "load_dotenv", lambda: None)
    monkeypatch.setenv("LINE_CHANNEL_SECRET", SECRET)
    monkeypatch.delenv("LINE_DRY_RUN", raising=False)
    assert send(TestClient(line_webhook.create_from_env()), event(1)) == 503
    monkeypatch.setenv("LINE_DRY_RUN", "1")
    assert send(TestClient(line_webhook.create_from_env()), event(1)) == 200
    assert (tmp_path / "line-dry.sqlite").exists()
    assert not (tmp_path / "line.sqlite").exists()


def test_reject_duplicate_signature_and_large_body(db):
    c = TestClient(create_line_app(SECRET, db))
    header = ("x-line-signature", "invalid")
    assert c.post(URL, headers=[header, header]).status_code == 401
    assert send(c, raw=b" " * (1024**2 + 1)) == 413
    assert not db.exists()


def test_default_quota_boundaries(db):
    received = []
    with TestClient(
        create_line_app(SECRET, db, received.append, clock=lambda: 500)
    ) as c:
        assert send(c, *(event(i) for i in range(21))) == 200
        assert len(received) == 20
        for user in range(14):
            assert send(c, *(event(f"{user}-{i}", str(user)) for i in range(20))) == 200
        assert len(received) == 300
        assert send(c, event(999, "new")) == 200
        assert len(received) == 300
