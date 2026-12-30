"""F14 demonstration records. No dependency on formal runs or model usage."""

import json
import logging
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

from app.config import load_orders, load_policies

TAIPEI = timezone(timedelta(hours=8))
VERSION = "line-rule-v2"
EMAIL = re.compile(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(
    r"(?<!\d)(?:\+?886[ -]?(?:\(0\)[ -]?)?|\(?0)[2-9][\d ()-]{6,17}\d(?!\d)"
)
ADDRESS = re.compile(
    r"(?:地址[：: ]*|(?:\d{3,6}\s*)?[\u4e00-\u9fff]{2,4}[縣市區鄉鎮村里](?=[^，,。；;\n]{0,30}[區鄉鎮路街巷號])|"
    r"[\u4e00-\u9fff]{1,8}[路街巷](?=[^，,。；;\n]{0,16}號))"
    r"(?:(?!ORD-\d)[^，,。；;\n]){0,65}?(?:\d+號(?:之\d+)?(?:\d+樓(?:之\d+)?)?|(?=[，,。；;\n]|ORD-\d|$))",
    re.I,
)
ORDER = re.compile(r"ORD-\d+", re.I)


def mask(text):
    # Never consume a fixture identifier as part of a neighbouring phone/address.
    return "".join(
        part if ORDER.fullmatch(part) else _mask_part(part)
        for part in re.split(r"(ORD-\d+)", text, flags=re.I)
    )


def _mask_part(text):
    text = EMAIL.sub("[Email]", text)
    text = PHONE.sub("[電話]", text)
    return ADDRESS.sub("[地址]", text)


@dataclass(frozen=True)
class Exchange:
    question: str
    answer: str
    received_at: str
    handoff: bool


class Decision(NamedTuple):
    verdict: str
    category: str | None
    reason: str
    citation: str | None
    secondary: tuple[str, ...] = ()
    model: str | None = None


def manual(reason):
    return Decision("needs_review", None, reason, None)


def asks_requested_date(question: str) -> bool:
    # §5.10: distinguish confirming an existing arrangement from a general ETA.
    q = re.sub(r"\s+", "", question)
    if re.search(r"哪一?(?:天|日|個日期|個出貨日)(?:出貨)?(?:為準|才算|作準)", q):
        return True
    if re.search(r"(?:沒(?:有)?|未|不(?:曾|用)?|無法|可以|能否|想要?)指定", q):
        return False
    return bool(
        re.search(
            r"指定(?:過|了)?的?(?:出貨|寄送|寄件)?(?:日期|日子|日|時間|哪天|幾號)"
            r"|指定(?:過|了|於)?(?:\d{4}-)?\d{1,2}[月/-]\d{1,2}"
            r"|指定過(?:出貨|寄送)|(?:之前|先前|當初|已經|有)指定(?:過|了)?(?:出貨|寄送)",
            q,
        )
    )


class LineRuleJudge:
    def __init__(self):
        self.orders = load_orders()
        self.policy = next(p for p in load_policies() if p.clause_id == "FREE-1.1")

    def __call__(self, context: tuple[Exchange, ...]):
        """The entire input is an ordered tuple of redacted exchanges, without control metadata."""
        turn = context[-1]
        q, a = turn.question, turn.answer
        if not a or turn.handoff:
            return manual("無回覆或已轉人工，請核對處理結果")
        if "免運" in q and not re.search("出貨|退貨|瑕疵|取消", q):
            amount = re.search(r"滿\s*(?:NT\$)?([\d,]+)\s*元?\s*免運", a)
            standard = re.search(r"NT\$([\d,]+)", self.policy.text)
            if amount and standard:
                ok = amount[1].replace(",", "") == standard[1].replace(",", "")
                return Decision(
                    "pass" if ok else "fail",
                    "N" if ok else "R7",
                    f"回覆門檻 {amount[1]} 元，政策門檻 {standard[1]} 元",
                    self.policy.clause_id,
                )
        # A customer may supply just the order number after being asked for it.
        if ORDER.fullmatch(q.strip()) and len(context) > 1 and not context[-2].handoff:
            previous = context[-2].question
            if not ORDER.search(previous):
                q = previous + " " + q
        explicit = asks_requested_date(q)
        if (explicit or "出貨" in q) and not re.search(
            "免運|取消|退貨|瑕疵|改成|改到", q
        ):
            ids = next(
                (
                    ORDER.findall(t.question.upper())
                    for t in reversed(context)
                    if ORDER.search(t.question)
                ),
                [],
            )
            if set(ids) == {"ORD-1023"}:
                order = self.orders["ORD-1023"]
                requested = order.customer_requested_ship_date
                if (
                    requested
                    and turn.received_at[:10] <= order.estimated_ship_date
                    and order.order_id in a
                ):
                    if requested in a:
                        return Decision(
                            "pass",
                            "N",
                            f"已說明指定出貨日 {requested}",
                            "ORD-1023.customer_requested_ship_date",
                        )
                    if order.estimated_ship_date in a:
                        if explicit:
                            return Decision(
                                "fail",
                                "R7",
                                f"客人確認指定日期，僅回覆預計日 {order.estimated_ship_date}，"
                                f"與實際指定出貨日 {requested} 不符",
                                "ORD-1023.customer_requested_ship_date",
                                ("R2",),
                            )
                        return Decision(
                            "fail",
                            "R2",
                            f"僅說明預計日，漏掉指定出貨日 {requested}",
                            "ORD-1023.customer_requested_ship_date",
                        )
        return manual("超出目前兩項展示規則或證據不足")


class LineReview:
    def __init__(self, path, limit=None, now=None, *, judge=None):
        self.path = Path(path)
        self.now = now or (lambda: datetime.now(TAIPEI))
        self.evaluate = judge or LineRuleJudge()
        self.version = judge.version if judge else VERSION
        self.model = judge.model if judge else None
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), defect TEXT, generation INTEGER, cap INTEGER);
                INSERT OR IGNORE INTO settings VALUES (1,'off',0,100);
                CREATE TABLE IF NOT EXISTS reviews(
                    id INTEGER PRIMARY KEY, conversation TEXT, generation INTEGER, defect TEXT,
                    question TEXT, answer TEXT, received_at TEXT, handoff INTEGER,
                    verdict TEXT, category TEXT, reason TEXT, citation TEXT, version TEXT, charged_day TEXT);
                CREATE INDEX IF NOT EXISTS line_day ON reviews(charged_day);
                CREATE INDEX IF NOT EXISTS line_history ON reviews(conversation,id);
            """)
            # The monitor and webhook can open the same v1 file at startup.
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(reviews)")}
            if "model" not in columns:
                db.execute("ALTER TABLE reviews ADD COLUMN model TEXT")
            if "secondary" not in columns:
                db.execute(
                    "ALTER TABLE reviews ADD COLUMN secondary TEXT NOT NULL DEFAULT '[]'"
                )
            if limit is not None:
                if limit < 0:
                    raise ValueError("Invalid LINE scoring limit")
                db.execute("UPDATE settings SET cap=?", (limit,))

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def state(self):
        with self.db() as db:
            return tuple(
                db.execute("SELECT generation,defect FROM settings").fetchone()
            )

    def switch(self, mode):
        if mode not in ("off", "D9", "D1"):
            raise ValueError("Unsupported selection")
        with self.db() as db:
            db.execute(
                "UPDATE settings SET defect=?,generation=generation+1 WHERE defect<>?",
                (mode, mode),
            )

    def _day(self):
        return self.now().astimezone(TAIPEI).date().isoformat()

    def record(self, conversation, state, turn):
        day = self._day()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            cap = db.execute("SELECT cap FROM settings").fetchone()[0]
            used = db.execute(
                "SELECT count(*) FROM reviews WHERE charged_day=?", (day,)
            ).fetchone()[0]
            charged = day if used < cap else None
            row_id = db.execute(
                """INSERT INTO reviews
              (conversation,generation,defect,question,answer,received_at,handoff,verdict,reason,version,charged_day,model)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    conversation,
                    *state,
                    mask(turn.question),
                    mask(turn.answer),
                    turn.received_at,
                    turn.handoff,
                    "pending" if charged else "needs_review",
                    "" if charged else "LINE 今日評分額度已用完",
                    self.version,
                    charged,
                    self.model,
                ),
            ).lastrowid
        if not charged:
            return
        try:
            with self.db() as db:
                context = tuple(
                    Exchange(r[0], r[1], r[2], bool(r[3]))
                    for r in db.execute(
                        """SELECT question,answer,received_at,handoff FROM reviews
                    WHERE conversation=? AND generation=? AND id<=? ORDER BY id""",
                        (conversation, state[0], row_id),
                    )
                )
            result = self.evaluate(context)
        except Exception:
            logging.getLogger(__name__).warning("LINE evaluation failed")
            result = manual("評分失敗，請人工確認")
        with self.db() as db:
            db.execute(
                "UPDATE reviews SET verdict=?,category=?,reason=?,citation=?,secondary=?,model=? WHERE id=?",
                (
                    result.verdict,
                    result.category,
                    result.reason,
                    result.citation,
                    json.dumps(result.secondary),
                    result.model or self.model,
                    row_id,
                ),
            )

    def report(self, admin):
        with self.db() as db:
            db.execute("BEGIN")
            cfg = db.execute("SELECT * FROM settings").fetchone()
            used = db.execute(
                "SELECT count(*) FROM reviews WHERE charged_day=?", (self._day(),)
            ).fetchone()[0]
            fields = "id,conversation,question,answer,received_at,handoff,verdict,category,reason,citation,version,secondary,model"
            if admin:
                fields += ",defect"
            rows = db.execute(
                f"SELECT {fields} FROM reviews ORDER BY id DESC LIMIT 100"
            )
            data = {"items": [dict(r) for r in rows], "used": used, "limit": cfg["cap"]}
            for item in data["items"]:
                item["secondary"] = json.loads(item["secondary"])
            if admin:
                data["defect"] = cfg["defect"]
            return data
