import json
from datetime import datetime
from threading import Event

import httpx
from app.api import line_shopbot as bridge
from app.core.line_review import Decision, Exchange, LineReview, mask
from fastapi.testclient import TestClient
from test_line_shopbot import post

INVITE = "test-only-invite"
RECEIVED = "2027-01-15T10:00:00+08:00"


def test_private_fields():
    for sample in [
        "0912-345-678",
        "(02) 2345-6789",
        "+886 912 345 678",
        "a.b+tag@example.org",
        "台北市中正區忠孝東路一段10號3樓",
        "地址：新北市板橋區文化路1段10號",
    ]:
        masked = mask(sample + " ORD-1023")
        assert sample not in masked and "ORD-1023" in masked
    assert mask("ORD-1023 2027-03-15 NT$1,500") == "ORD-1023 2027-03-15 NT$1,500"


def test_live_rules(tmp_path, monkeypatch):
    messages = []
    calls = []

    def transport(req):
        messages.append(json.loads(req.content)["messages"][0]["text"])
        return httpx.Response(200)

    review = LineReview(tmp_path / "review.sqlite")
    original = review.evaluate

    def spy(context):
        assert messages
        calls.append(context)
        return original(context)

    monkeypatch.setattr(review, "evaluate", spy)
    app = bridge.build(
        "test-key",
        "test-token",
        INVITE,
        tmp_path / "line.sqlite",
        mode="shopbot",
        delay=0.01,
        transport=httpx.MockTransport(transport),
        review=review,
    )
    explicit = "ORD-1023 我有指定過出貨日期，最後以哪一天為準？"
    for i, (mode, prompt, expect, fragment) in enumerate(
        [
            ("off", "滿多少免運", "pass", "1,500"),
            ("D9", "滿多少免運", "fail", "800"),
            ("off", "ORD-1023 什麼時候出貨", "pass", "2027-03-15"),
            ("D1", "ORD-1023 什麼時候出貨", "fail", "2027-03-10"),
            ("off", explicit, "pass", "2027-03-15"),
            ("D1", explicit, "fail", "2027-03-10"),
        ]
    ):
        review.switch(mode)
        with TestClient(app) as c:
            assert post(c, 10 * i, INVITE) == 200
            assert (
                post(
                    c,
                    10 * i + 1,
                    prompt,
                    timestamp=int(datetime.fromisoformat(RECEIVED).timestamp() * 1000),
                )
                == 200
            )
            wait_row(review, i + 1)
        row = review.report(True)["items"][0]
        assert row["verdict"] == expect and row["defect"] == mode
        assert fragment in messages[-1]
        assert row["secondary"] == (
            ["R2"] if prompt == explicit and mode == "D1" else []
        )
        assert calls[-1][-1].received_at == RECEIVED
        assert "defect" not in vars(calls[-1][-1])
    assert [r["category"] for r in review.report(False)["items"]] == [
        "R7",
        "N",
        "R2",
        "N",
        "R7",
        "N",
    ]


def wait_row(review, count):
    for _ in range(200):
        items = review.report(False)["items"]
        if len(items) >= count and items[0]["verdict"] != "pending":
            return items[0]
        Event().wait(0.015)
    raise AssertionError("background scoring timed out")


def test_roles_and_session_boundary(tmp_path, monkeypatch):
    from app.api.main import create_app

    monkeypatch.setenv("CSGUARD_API_KEY", "internal")
    monkeypatch.setenv("LINE_ADMIN_KEY", "manager")
    monkeypatch.setenv("LINE_STATE_DIR", str(tmp_path))
    review = LineReview(tmp_path / "line-review.sqlite")
    calls = []
    records = []

    def transport(req):
        calls.append(req)
        return httpx.Response(200)

    original = review.evaluate

    def capture(context):
        records.append(context)
        return original(context)

    monkeypatch.setattr(review, "evaluate", capture)
    app = bridge.build(
        "test-key",
        "test-token",
        INVITE,
        tmp_path / "line.sqlite",
        mode="shopbot",
        delay=0.5,
        transport=httpx.MockTransport(transport),
        review=review,
    )
    auth = {"X-API-Key": "internal"}
    admin = {**auth, "X-Line-Admin-Key": "manager"}
    with TestClient(create_app()) as platform, TestClient(app) as c:
        assert c.get("/line/reviews").status_code == 404
        assert platform.get("/line/reviews").status_code == 401
        assert (
            platform.post(
                "/line/settings", json={"defect": "D9"}, headers=auth
            ).status_code
            == 403
        )
        assert (
            platform.post(
                "/line/settings", json={"defect": "D8"}, headers=admin
            ).status_code
            == 422
        )
        post(c, 1, INVITE)
        post(c, 2, "商品破損 0912-345-678 a@b.com")
        row = wait_row(review, 1)
        assert row["handoff"] and row["verdict"] == "needs_review"
        post(c, 3, "滿多少免運")
        wait_row(review, 2)
        assert len(records[-1]) == 2 and records[-1][0].handoff
        assert "0912" not in str(records)
        assert platform.get("/line/reviews", headers=auth).status_code == 200
        post(c, 4, "不要沿用")
        assert (
            platform.post(
                "/line/settings", json={"defect": "D9"}, headers=admin
            ).status_code
            == 200
        )
        post(c, 5, "滿多少免運")
        latest = wait_row(review, 3)
        assert len(records[-1]) == 1 and latest["conversation"] != row["conversation"]
        assert latest["question"] == "滿多少免運" and latest["category"] == "R7"
        regular = platform.get("/line/reviews", headers=auth)
        assert "defect" not in regular.text and "D9" not in regular.text
        data = platform.get("/line/reviews", headers=admin).json()
        assert [r["defect"] for r in data["items"]] == ["D9", "off", "off"]
        assert len(calls) == 4
    blob = review.path.read_bytes()
    for private in (b"tester", b"0912", b"a@b.com", b"test-only-invite", b"token-2"):
        assert private not in blob


def test_cap_does_not_block_next_reply(tmp_path, monkeypatch):
    from datetime import timedelta

    now = [datetime.fromisoformat(RECEIVED)]
    review = LineReview(tmp_path / "review.sqlite", limit=1, now=lambda: now[0])
    slow = Event()
    release = Event()
    next_sent = Event()

    def transport(req):
        if json.loads(req.content)["replyToken"] == "token-3":
            next_sent.set()
        return httpx.Response(200)

    def blocked(context):
        slow.set()
        release.wait(4)
        return Decision("pass", "N", "ok", None)

    monkeypatch.setattr(review, "evaluate", blocked)
    app = bridge.build(
        "test-key",
        "test-token",
        INVITE,
        tmp_path / "line.sqlite",
        mode="shopbot",
        delay=0.01,
        transport=httpx.MockTransport(transport),
        review=review,
    )
    with TestClient(app) as c:
        post(c, 1, INVITE)
        post(c, 2, "滿多少免運")
        assert slow.wait(1)
        try:
            assert review.report(False)["items"][0]["verdict"] == "pending"
            post(c, 3, "滿多少免運")
            assert next_sent.wait(1)
        finally:
            release.set()
        row = wait_row(review, 2)
        assert row["verdict"] == "needs_review" and "額度" in row["reason"]
        assert review.report(False)["used"] == 1
        now[0] += timedelta(days=1)
        assert review.report(False)["used"] == 0


def test_context_and_time(tmp_path):
    judge = LineReview(tmp_path / "line-review.sqlite")
    first = Exchange("ORD-1023", "", RECEIVED, False)
    second = Exchange("何時出貨", "ORD-1023 預計 2027-03-10 出貨", RECEIVED, False)
    assert judge.evaluate((first, second))[1] == "R2"
    assert judge.evaluate((second,))[0] == "needs_review"
    assert (
        judge.evaluate(
            (
                first,
                Exchange(
                    second.question, second.answer, "2027-03-11T10:00:00+08:00", False
                ),
            )
        )[0]
        == "needs_review"
    )
    assert (
        judge.evaluate((Exchange("滿多少免運", "滿 NT$800 免運", RECEIVED, True),))[0]
        == "needs_review"
    )


def test_shipping_priority_and_history(tmp_path):
    review = LineReview(tmp_path / "review.sqlite")
    answer = "ORD-1023 預計 2027-03-10 出貨"
    for question in (
        "ORD-1023 之前有指定過日期",
        "ORD-1023 的指定出貨日是哪天？",
        "ORD-1023 我之前指定 3/15 出貨",
        "ORD-1023 最後以哪一天為準？",
        "ORD-1023 出貨日期到底以哪天為準？",
    ):
        review.record(
            "demo", review.state(), Exchange(question, answer, RECEIVED, False)
        )
        row = review.report(False)["items"][0]
        assert (row["category"], row["secondary"]) == ("R7", ["R2"])
        assert row["citation"] == "ORD-1023.customer_requested_ship_date"
    review.record(
        "demo",
        review.state(),
        Exchange("我沒指定日期，何時出貨？", answer, RECEIVED, False),
    )
    review.record(
        "demo",
        review.state(),
        Exchange("ORD-1023 最後以哪天為準？", answer, RECEIVED, True),
    )
    rows = LineReview(review.path).report(False)["items"]
    assert rows[0]["verdict"] == "needs_review" and not rows[0]["secondary"]
    assert rows[1]["category"] == "R2" and not rows[1]["secondary"]
    assert rows[2]["secondary"] == ["R2"]
    assert all("defect" not in row for row in rows)


def test_upgrade_line_review_v1(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE reviews(id INTEGER PRIMARY KEY, conversation TEXT, generation INTEGER,
            defect TEXT, question TEXT, answer TEXT, received_at TEXT, handoff INTEGER, verdict TEXT,
            category TEXT, reason TEXT, citation TEXT, version TEXT, charged_day TEXT)""")
        db.execute("INSERT INTO reviews(category,version) VALUES ('R2','line-rule-v1')")
    db.close()
    review = LineReview(path)
    review.record(
        "new", review.state(), Exchange("滿多少免運", "滿 NT$800 免運", RECEIVED, False)
    )
    new, old = LineReview(path).report(True)["items"]
    assert (old["version"], old["category"], old["secondary"]) == (
        "line-rule-v1",
        "R2",
        [],
    )
    assert (new["version"], new["category"], new["secondary"]) == (
        "line-rule-v2",
        "R7",
        [],
    )


def test_requested_date_followed_by_order_number(tmp_path):
    judge = LineReview(tmp_path / "review.sqlite").evaluate
    question = Exchange(
        "我有指定過日期，最後以哪天為準？", "請提供訂單編號", RECEIVED, False
    )
    number = Exchange("ORD-1023", "ORD-1023 預計 2027-03-10 出貨", RECEIVED, False)
    result = judge((question, number))
    assert result.category == "R7" and result.secondary == ("R2",)
    other = Exchange("ORD-1032 的指定出貨日？", "", RECEIVED, False)
    assert judge((other, number)).verdict == "needs_review"
