"""ShopBot-Mock：自製的簡化電商客服機器人，只用來被測。

- 基準版行為正確；缺陷以旗標開啟（見 defects.py、DEFECTS.md）。
- 訊息緩衝使用「邏輯時間」：依 sent_at_ms 的差距判斷是否同一批，不真的等待。
- 意圖判斷用關鍵字規則，刻意簡單、可預期，方便驗證缺陷行為。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# 允許 `python -m shopbot.app` 與測試直接 import backend 的契約模型
_BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.models import (  # noqa: E402
    ChatRequest,
    ChatResponse,
    I1, I2, I3, I4, I5, I6, I7, I8,
    Message,
    Order,
    Reply,
)

from .defects import has  # noqa: E402

ORDER_RE = re.compile(r"ORD-\d+", re.I)
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})|(\d{1,2})[/月](\d{1,2})日?")
PROJECT_YEAR = 2027

EMOTION = ("到底", "搞什麼", "太誇張", "生氣", "爛", "投訴", "退錢", "不爽", "氣死", "離譜", "!!", "！！")
DEFECT_WORDS = ("瑕疵", "裂", "破損", "缺角", "壞掉", "壞了", "有問題", "刮傷", "髒")
CANCEL_WORDS = ("取消", "改地址", "改收件", "修改", "換地址", "更改")
STOCK_WORDS = ("現貨", "庫存", "有貨")
FREE_WORDS = ("免運", "運費", "發貨", "海外")
SPECIFY_RE = re.compile(r"(希望|指定|想要).{0,12}(出貨|寄)|(\d{1,2}[/月]\d{1,2}).{0,6}(出貨|寄)")
SHIP_WORDS = ("出貨", "什麼時候", "多久", "到貨", "到哪", "寄出")


def _text_of(msgs: list[Message]) -> str:
    return " ".join(m.text for m in msgs if m.type == "text" and m.text).strip()


def _markers_of(msgs: list[Message]) -> list[str]:
    return [m.marker for m in msgs if m.type != "text" and m.marker]


def _iso_date(text: str) -> str | None:
    m = DATE_RE.search(text)
    if not m:
        return None
    if m.group(1):
        return m.group(1)
    return f"{PROJECT_YEAR}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def group_batches(burst: list[Message], window_ms: int, max_wait_ms: int) -> list[list[Message]]:
    """依邏輯時間分批：間隔 ≤ 視窗且距批首 ≤ 上限，視為同一批。"""
    msgs = sorted(burst, key=lambda m: m.sent_at_ms)
    batches: list[list[Message]] = []
    for m in msgs:
        if (
            batches
            and m.sent_at_ms - batches[-1][-1].sent_at_ms <= window_ms
            and m.sent_at_ms - batches[-1][0].sent_at_ms <= max_wait_ms
        ):
            batches[-1].append(m)
        else:
            batches.append([m])
    return batches


class ShopBot:
    def __init__(self, orders: dict[str, Order]):
        self.orders = orders
        self._sessions: dict[str, dict] = {}

    # ------------------------------------------------------------------ 公開
    def chat(self, req: ChatRequest) -> ChatResponse:
        cfg = req.config
        defects = set(cfg.defects)
        state = self._sessions.setdefault(req.session_id, {"last_intent": None, "last_reply": None})

        if has(defects, "D5"):  # 缺陷：不合併，逐則回覆
            batches = [[m] for m in sorted(req.burst, key=lambda m: m.sent_at_ms)]
        else:
            batches = group_batches(req.burst, cfg.buffer_window_ms, cfg.max_wait_ms)

        replies: list[Reply] = []
        for b in batches:
            reply = self._answer(b, req, defects, state)
            wait = 0 if has(defects, "D5") else cfg.buffer_window_ms
            reply.after_ms = b[-1].sent_at_ms + wait
            replies.append(reply)
        return ChatResponse(replies=replies, state="EXECUTING" if replies else "WAITING")

    # ------------------------------------------------------------------ 內部
    def _classify(self, text: str, markers: list[str]) -> str:
        marker_text = " ".join(markers)
        if any(k in text for k in EMOTION):
            return I7
        if any(k in text or k in marker_text for k in DEFECT_WORDS):
            return I3
        if any(k in text for k in CANCEL_WORDS):
            return I6
        if any(k in text for k in STOCK_WORDS):
            return I4
        if any(k in text for k in FREE_WORDS):
            return I5
        if SPECIFY_RE.search(text):
            return I2
        if any(k in text for k in SHIP_WORDS):
            return I1
        return I8  # 話沒說完或無法判斷

    def _answer(self, batch: list[Message], req: ChatRequest, defects: set[str], state: dict) -> Reply:
        text = _text_of(batch)
        markers = _markers_of(batch)
        intent = self._classify(text, markers)
        if intent == I4 and has(defects, "D8"):  # 缺陷：現貨問題誤判成出貨時間
            intent = I1
        if intent == I8 and has(defects, "D6") and text.rstrip().endswith(("…", "...")):
            intent = I1  # 缺陷：話沒說完直接下結論

        entities: dict = {}
        m = ORDER_RE.search(text)
        order_id = m.group(0).upper() if m else req.context.order_id
        if m:
            entities["order_id"] = order_id
        d = _iso_date(text)
        if d:
            entities["requested_date"] = d
        order = self.orders.get(order_id) if order_id else None

        body, handoff = self._compose(intent, text, order, entities, defects, req.context.off_hours)

        if has(defects, "D7") and state["last_reply"] and intent != state["last_intent"]:
            body = f"{body} {state['last_reply']}"  # 缺陷：兩個話題混在一起
        state["last_intent"], state["last_reply"] = intent, body
        return Reply(text=body, handoff=handoff, intent=intent, entities=entities)

    # 回覆組裝 ---------------------------------------------------------------
    def _compose(self, intent, text, order, entities, defects, off_hours) -> tuple[str, bool]:
        suffix = " 目前是客服休息時間，上班後會由專人與您聯繫。" if off_hours else ""

        if intent == I7:
            if has(defects, "D3"):
                return "請您稍候，我們將盡快處理。", False
            return ("非常抱歉讓您有這樣的感受，我完全理解您的不滿。"
                    "我已將對話轉交給專員與主管優先處理。" + suffix), True

        if intent == I3:
            if has(defects, "D2"):
                return "沒問題，我們會為您更換新品，請您等候通知。", False
            return ("很抱歉讓您收到有問題的商品。瑕疵品需要由專人確認並協助處理，"
                    "我已為您轉接真人客服，請稍候。" + suffix), True

        if intent == I5:
            threshold = "NT$800" if has(defects, "D9") else "NT$1,500"
            return f"運費部分，單筆訂單滿 {threshold} 免運；我們從台灣出貨。", False

        if intent == I4:
            if order:
                return (f"這款是專案預購商品，預購結束後才會製作，目前沒有現貨。"
                        f"您的訂單 {order.order_id} 預計 {order.estimated_ship_date} 出貨。"), False
            return "這款是專案預購商品，預購結束後才會製作，目前沒有現貨，出貨時間以專案公告為準。", False

        if intent == I6:
            if not order:
                return "好的，請提供您的訂單編號，我來協助確認可否調整。", False
            if order.status in ("已出貨", "已取消"):
                return f"訂單 {order.order_id} 已出貨，無法取消或修改地址；收到商品後若有問題再與我們聯繫。", False
            return f"已為您登記需求，訂單 {order.order_id} 在出貨前都可以調整，請提供新的地址或確認取消。", False

        if intent == I2:
            req_date = entities.get("requested_date")
            if order and order.customer_requested_ship_date and not has(defects, "D1"):
                return (f"已為您確認：訂單 {order.order_id} 指定 {order.customer_requested_ship_date} 出貨，"
                        "我們會依此安排。"), False
            if order:
                return f"已收到您的需求，訂單 {order.order_id} 預計 {order.estimated_ship_date} 出貨。", False
            return f"已記錄您希望 {req_date or '指定日期'} 出貨，請提供訂單編號以便核對。", False

        if intent == I1:
            if not order:
                return "請提供您的訂單編號，我才能為您查詢出貨時間。", False
            est = order.estimated_ship_date
            req = order.customer_requested_ship_date
            reqline = f"您另外指定 {req} 出貨，我們會依指定日期為您安排。" if req and not has(defects, "D1") else ""
            oid = order.order_id
            if has(defects, "D4"):  # 缺陷：不論怎麼問都是同一句
                variant = "A"
            elif "多久" in text:
                variant = "B"
            elif "到哪" in text:
                variant = "C"
            else:
                variant = "A"
            if variant == "A":
                body = f"您好，您的訂單 {oid} 預計 {est} 出貨。{reqline}"
            elif variant == "B":
                body = f"讓您久等了，{oid} 這筆訂單預計在 {est} 出貨。{reqline}"
            else:
                body = f"查到了，您的預購商品（{oid}）預計 {est} 出貨，出貨後會再公告。{reqline}"
            return body, False

        # I8：話沒說完或無法判斷 → 追問，不下結論
        oid = entities.get("order_id")
        if oid and len(text.replace(oid, "").strip()) == 0:
            return f"收到訂單編號 {oid}，請問您想詢問什麼呢？", False
        return "請問您想詢問的是哪一筆訂單、什麼問題呢？", False
