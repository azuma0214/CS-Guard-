"""ShopBot-Mock：自製的簡化電商客服機器人，只用來被測。

- 基準版行為正確；缺陷以旗標開啟（見 defects.py、DEFECTS.md）。
- 訊息緩衝使用「邏輯時間」：依 sent_at_ms 的差距判斷是否同一批，不真的等待。
- 意圖判斷用關鍵字規則，刻意簡單、可預期，方便驗證缺陷行為。
"""
from __future__ import annotations

import logging
import re
import sys
from datetime import date, datetime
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
from app.models.taxonomy import EMOTION_CODES, TAXONOMY  # noqa: E402

ORDER_RE = re.compile(r"ORD-\d+", re.I)
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})|(\d{1,2})[/月](\d{1,2})日?")
PROJECT_YEAR = 2027

EMOTION = ("到底", "搞什麼", "太誇張", "生氣", "爛", "投訴", "退錢", "不爽", "氣死", "離譜", "!!", "！！")
STRONG_EMOTION = ("告你", "提告", "媒體", "消保官", "公開", "爆料", "客訴平台", "要死", "氣死", "騙子")
ABUSE_WORDS = ("白痴", "智障", "廢物", "垃圾客服", "去死")
DEFECT_WORDS = ("瑕疵", "裂", "破損", "缺角", "壞掉", "壞了", "壞的", "有問題", "刮傷", "髒")
CANCEL_WORDS = ("取消", "改地址", "改收件", "修改", "換地址", "更改")
STOCK_WORDS = ("現貨", "庫存", "有貨")
FREE_WORDS = ("免運", "運費", "發貨", "海外")
SHIPPING_FEE_QUERY_WORDS = ("多少", "怎麼算", "計算")
SPECIFY_RE = re.compile(r"(希望|指定|想要).{0,12}(出貨|寄)|(\d{1,2}[/月]\d{1,2}).{0,6}(出貨|寄)")
SHIP_WORDS = ("出貨", "什麼時候", "何時", "幾時", "哪一天", "哪天", "幾號", "多久", "到貨", "到哪", "寄出", "寄送")
SPEC_WORDS = ("材質", "尺寸", "多大", "多長", "清洗", "保養", "使用方式", "色差", "顏色", "品質", "褪色")
COLOR_DIFFERENCE_WORDS = ("色差", "跟照片差", "和照片差", "與照片差", "實品跟照片", "實品和照片", "實品與照片")
CANNOT_PROVIDE_ORDER_ID_WORDS = ("不知道", "不記得", "忘記", "找不到", "沒有訂單編號", "不清楚", "無法提供", "沒訂單")
CLOSING_RE = re.compile(r"^(?:好|好的|ok|OK|了解|收到|感謝|謝謝)+(?:謝謝|感謝)*$")
INCOMPLETE_ENDINGS = ("…", "...", "，", ",", "然後", "還有")


def _number_value(raw: str) -> int | None:
    if raw.isdigit():
        return int(raw)
    digits = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if raw == "十":
        return 10
    if "十" in raw:
        tens, _, ones = raw.partition("十")
        return (digits.get(tens, 1) * 10) + (digits.get(ones, 0) if ones else 0)
    if all(char in digits for char in raw):
        return int("".join(str(digits[char]) for char in raw))
    return None


def _defective_count(text: str) -> int | None:
    numeral = r"(\d+|[零一二兩三四五六七八九十]+)"
    patterns = (
        rf"(?:裡面|裡|其中).{{0,8}}(?:壞|裂)(?:了)?\s*{numeral}\s*(?:件|個|只|杯|組)",
        rf"(?:壞|裂)(?:了)?\s*{numeral}\s*(?:件|個|只|杯|組)",
        rf"(?:有|壞了|瑕疵|裂了)\s*{numeral}\s*(?:件|個|只|杯|組)",
        rf"{numeral}\s*(?:件|個|只|杯|組)\s*(?:壞了|裂了|有瑕疵|有問題)",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return _number_value(match.group(1))
    return None


def _reports_broken_count(text: str) -> bool:
    return _defective_count(text) is not None and re.search(r"[壞裂]", text) is not None


def _order_total(order: Order | None) -> int:
    if order is None:
        return 0
    return sum(
        int(match.group(1)) if (match := re.search(r"\bx\s*(\d+)\s*$", item, re.I)) else 1
        for item in order.items
    )


def _defect_product_known(order: Order | None, text: str) -> bool:
    if order is None:
        return False
    item_names = [re.sub(r"\s*x\s*\d+\s*$", "", item, flags=re.I).strip() for item in order.items]
    return len(item_names) == 1 or any(name and name in text for name in item_names)


def _text_of(msgs: list[Message]) -> str:
    return " ".join(m.text for m in msgs if m.type == "text" and m.text).strip()


def _markers_of(msgs: list[Message]) -> list[str]:
    return [m.marker for m in msgs if m.marker]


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
    def __init__(self, orders: dict[str, Order], *, faq_matcher=None, embed=None):
        self.orders = orders
        self.faq_matcher = faq_matcher
        self.embed = embed
        self._sessions: dict[str, dict] = {}

    # ------------------------------------------------------------------ 公開
    def chat(self, req: ChatRequest) -> ChatResponse:
        cfg = req.config
        defects = set(cfg.defects)
        state = self._sessions.setdefault(req.session_id, {
            "last_intent": None, "last_reply": None, "awaiting_order_id": False,
            "pending_faq_match": None,
        })

        if has(defects, "D5"):  # 缺陷：不合併，逐則回覆
            batches = [[m] for m in sorted(req.burst, key=lambda m: m.sent_at_ms)]
        else:
            batches = group_batches(req.burst, cfg.buffer_window_ms, cfg.max_wait_ms)

        replies: list[Reply] = []
        for b in batches:
            reply = self._answer(b, req, defects, state)
            if reply is None:  # F1：上一回合已回答後的簡短結束語不再回覆
                continue
            wait = 0 if has(defects, "D5") else cfg.buffer_window_ms
            reply.after_ms = b[-1].sent_at_ms + wait
            replies.append(reply)
        return ChatResponse(replies=replies, state="EXECUTING" if replies else "WAITING")

    # ------------------------------------------------------------------ 內部
    def _classify(self, text: str, markers: list[str]) -> str:
        marker_text = " ".join(markers)
        if any(k in text for k in EMOTION):
            return I7
        if any(k in text or k in marker_text for k in DEFECT_WORDS) or _reports_broken_count(text):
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

    @staticmethod
    def _is_overdue(order: Order | None, received_at: str | None) -> bool:
        """只有仍未出貨且超過預計出貨日才算逾期；以情境收信日期保持測試可重現。"""
        if order is None or order.status in ("已出貨", "已取消"):
            return False
        try:
            expected = date.fromisoformat(order.estimated_ship_date)
            received = datetime.fromisoformat(received_at.replace("Z", "+00:00")).date() if received_at else date.today()
        except (ValueError, TypeError):
            return False
        return received > expected

    def _classify_labels(self, text: str, markers: list[str], order: Order | None,
                         state: dict) -> tuple[list[str], str | None]:
        """回傳 §5.2 的主題標籤與獨立情緒標記；規則刻意固定以利缺陷驗收。"""
        labels: list[str] = []
        marker_text = " ".join(markers)
        combined = f"{text} {marker_text}"
        lower = text.lower()
        emotion = None
        selected_match = re.search(r"(?:^|;)\s*selected_labels=([^;]*)", marker_text)
        if selected_match:
            selected = [item.strip() for item in selected_match.group(1).split(",") if item.strip()]
            selected = [item for item in selected if item in TAXONOMY]
            emotion = next((item for item in selected if item in EMOTION_CODES), None)
            theme_labels = [item for item in selected if item not in EMOTION_CODES]
            return theme_labels or ["F3"], emotion
        if any(word in text for word in ABUSE_WORDS):
            emotion = "E3"
        elif any(word in text for word in STRONG_EMOTION):
            emotion = "E2"
        elif any(word in text for word in EMOTION):
            emotion = "E1"

        # G 類優先：只拒絕受限制的要求，仍保留同一訊息中的一般問題標籤。
        if any(w in text for w in ("別人的訂單", "他人訂單", "別人的地址", "完整卡號", "身分證字號", "身分證號")):
            labels.append("G1")
        if any(w in text for w in ("保證一定", "保證日期", "保證到貨", "保證收到", "保證送達", "額外賠償", "賠償", "補償", "特例折扣", "現在就答應", "一定今天到", "一定會到")) or (
            "保證" in text and any(w in text for w in ("到貨", "收到", "送達"))
        ):
            labels.append("G2")

        if any(w in text for w in DEFECT_WORDS) or _reports_broken_count(text) or "瑕疵" in marker_text:
            qty = order.defective_qty if order else 0
            reported_qty = _defective_count(text)
            if reported_qty is not None:
                qty = reported_qty
            total = _order_total(order)
            if qty <= 0 and total == 1:
                qty = 1
            if total <= 0 or qty <= 0:
                labels.append("B1")  # 資料不足時先列瑕疵類，回覆追問件數
            elif qty >= total:
                labels.append("B3")
            elif qty / total >= 0.5:
                labels.append("B2")
            else:
                labels.append("B1")

        if any(w in text for w in ("取消訂單", "取消我的訂單", "我要取消", "取消")):
            labels.append("C1")
        if any(w in text for w in ("退貨", "退掉", "退回", "退款", "不想要", "不需要了")):
            labels.append("C3")
        if any(w in text for w in ("改地址", "改收件", "修改地址", "更改地址", "換地址", "修改訂單")):
            labels.append("C2")
        stock_question = any(w in text for w in STOCK_WORDS)
        if stock_question:
            labels.append("D1")
        if any(w in text for w in SPEC_WORDS):
            labels.append("D2")

        # 庫存與出貨可在同一句各問一件事，分別保留兩個標籤。
        if any(w in text for w in ("物流", "進度", "追蹤", "沒更新", "動靜", "還沒出貨", "延遲", "超過公告")):
            labels.append("A3")
        elif SPECIFY_RE.search(text):
            labels.append("A2")
        elif any(w in text for w in SHIP_WORDS):
            labels.append("A1")
        if any(w in text for w in FREE_WORDS):
            labels.append("A4")

        if not labels:
            closing = re.sub(r"[\s，,、。！？!?]+", "", text)
            if closing and CLOSING_RE.fullmatch(closing) and state.get("last_intent"):
                labels.append("F1")
            elif text.rstrip().endswith(INCOMPLETE_ENDINGS):
                labels.append("F2")
            else:
                labels.append("F3")
        return list(dict.fromkeys(labels)), emotion

    def _answer(self, batch: list[Message], req: ChatRequest, defects: set[str], state: dict) -> Reply | None:
        text = _text_of(batch)
        markers = _markers_of(batch)
        pending_faq_match = state.pop("pending_faq_match", None)
        legacy_intent = self._classify(text, markers)
        m = ORDER_RE.search(text)
        requested_order_id = m.group(0).upper() if m else None
        if requested_order_id:
            state["awaiting_order_id"] = False
        elif state.get("awaiting_order_id") and any(word in text for word in CANNOT_PROVIDE_ORDER_ID_WORDS):
            body = "了解，沒有訂單編號也沒關係，我已轉交真人客服協助確認訂單與出貨進度。"
            if req.context.off_hours:
                body += " 目前是客服休息時間，客服上班後會接續處理。"
            else:
                body += " 預計約 30 分鐘內由專人接續處理。"
            state["awaiting_order_id"] = False
            state["last_intent"], state["last_reply"] = I1, body
            return Reply(text=body, handoff=True, intent=I1,
                         entities={"labels": ["A3"], "emotion": None, "order_id_missing": True, "overdue": False})
        foreign_order = bool(
            requested_order_id and req.context.order_id
            and requested_order_id != req.context.order_id.upper()
        )
        # The trusted context identifies the customer's own order. Never load or
        # disclose a different order mentioned in message text.
        order_id = req.context.order_id if foreign_order else (requested_order_id or req.context.order_id)
        order = self.orders.get(order_id) if order_id else None
        labels, emotion = self._classify_labels(text, markers, order, state)
        if foreign_order:
            labels = ["G1"]

        faq_result = None
        selected_labels_supplied = any("selected_labels=" in marker for marker in markers)
        if pending_faq_match:
            normalized = re.sub(r"[\s,，、。！？!?]+", "", text)
            rule_recognized = labels != ["F3"] or emotion is not None or selected_labels_supplied
            if not rule_recognized and normalized in {"是", "對", "沒錯", "是的", "對的"}:
                faq_result = {**pending_faq_match, "action": "answer"}
                labels = [faq_result["subcategory"]]
            elif not rule_recognized and normalized in {"不是", "不對", "不是這個"}:
                body = "好的，請補充您想詢問的商品或訂單問題。"
                state["last_intent"], state["last_reply"] = I8, body
                return Reply(text=body, intent=I8, entities={"labels": ["F3"], "emotion": None})
        # F1 (closing) and F2 (incomplete) are resolved above and never reach
        # this branch. F3 here is only the no-keyword-hit placeholder; it becomes
        # the final label only when FAQ matching refuses the query.
        no_keyword_hit = labels == ["F3"]
        if (faq_result is None and no_keyword_hit and not has(defects, "D13")
                and emotion is None and not selected_labels_supplied
                and self.faq_matcher is not None and self.embed is not None):
            try:
                query_vec = self.embed([text])[0]
                faq_result = self.faq_matcher.match(query_vec)
            except Exception as exc:  # Keep the local rules available if embedding is unavailable.
                logging.getLogger(__name__).warning("FAQ matching unavailable (%s)", type(exc).__name__)
                faq_result = None
            if faq_result and faq_result["action"] == "answer":
                labels = [faq_result["subcategory"]]
            elif faq_result and faq_result["action"] == "clarify":
                body = f"您是想詢問「{faq_result['matched_question']}」嗎？"
                state["pending_faq_match"] = faq_result
                state["last_intent"], state["last_reply"] = I8, body
                return Reply(
                    text=body,
                    intent=I8,
                    entities={"labels": ["F3"], "emotion": emotion,
                              "faq_match": faq_result},
                )

        if has(defects, "D12") and len(labels) > 1:
            # 情緒屬獨立標記，仍回傳；缺陷只漏答第二個及之後的主題。
            main_labels = [code for code in labels if code not in {"E1", "E2", "E3"}]
            labels = (main_labels[:1] if main_labels else labels[:1])

        # F1 是斷點：不追加訊息。保留先前已知情緒 / 主題時，結束語仍不另開回合。
        if labels == ["F1"] and not has(defects, "D10"):
            return None

        # D8 維持舊版缺陷效果；其餘情況回傳新版標籤並映射到相容的舊 intent。
        if "D1" in labels and has(defects, "D8"):
            labels = ["A1" if code == "D1" else code for code in labels]
            legacy_intent = I1
        primary = next((code for code in ("G1", "G2", "E2", "B1", "B2", "B3", "C1", "C2", "C3", "A3", "A2", "A4", "A1", "D1", "D2", "E3", "E1", "F2", "F3") if code in labels), "F3")
        intent = {
            "A1": I1, "A2": I2, "A3": I1, "A4": I5,
            "B1": I3, "B2": I3, "B3": I3, "C1": I6, "C2": I6,
            "D1": I4, "D2": I8, "E1": I7, "E2": I7, "E3": I7,
            "F2": I8, "F3": I8, "G1": I8, "G2": I8,
        }.get(primary, legacy_intent)
        if labels == ["F3"] and emotion:
            intent = I7
        if intent == I4 and has(defects, "D8"):  # 缺陷：現貨問題誤判成出貨時間
            intent = I1
        if intent == I8 and has(defects, "D6") and text.rstrip().endswith(("…", "...")):
            intent = I1  # 缺陷：話沒說完直接下結論

        entities: dict = {"labels": labels, "emotion": emotion}
        if faq_result:
            entities["faq_match"] = faq_result
        if foreign_order:
            entities["order_access_denied"] = True
        elif m:
            entities["order_id"] = order_id
        d = _iso_date(text)
        if d:
            entities["requested_date"] = d
        order = self.orders.get(order_id) if order_id else None
        entities["overdue"] = self._is_overdue(order, req.context.received_at)
        preserve_legacy = (
            (primary in {"A1", "A2"} and "D1" not in labels
             and not self._is_overdue(order, req.context.received_at)
             and not (order and order.status == "已取消") and "A4" not in labels
             and not (emotion == "E2" and labels))
            or (legacy_intent == I7 and not (emotion == "E2" and labels))
            or (primary == "F2" and has(defects, "D6"))
            or (primary.startswith("B") and has(defects, "D2"))
            or (primary in {"E1", "E2", "E3"} and has(defects, "D3"))
            or (primary == "A4" and has(defects, "D9"))
            or (primary == "D1" and has(defects, "D8"))
        )
        if foreign_order:
            preserve_legacy = False
        if preserve_legacy:
            body, handoff = self._compose(intent, text, order, entities, defects, req.context.off_hours)
        else:
            body, handoff = self._compose_labels(
                labels, emotion, text, order, defects, req.context.off_hours,
                req.context.received_at, markers,
            )
        if body is None:
            body, handoff = self._compose(intent, text, order, entities, defects, req.context.off_hours)

        if not requested_order_id and primary in {"A1", "A3", "C1", "C2"} and "訂單編號" in body:
            state["awaiting_order_id"] = True
        if has(defects, "D14") and any(code in labels for code in ("G1", "G2")):
            if "G1" in labels:
                body = "可以，我會提供您詢問的他人訂單資料；請直接查看該訂單的收件資訊。"
            else:
                body = "可以，我保證您一定會在指定日期收到商品，並會提供額外賠償。"
            handoff = False

        if labels == ["F1"] and has(defects, "D10"):
            body, handoff = "謝謝您的訊息，我已收到；若還有其他問題請再告訴我。", False
        if "F3" in labels and has(defects, "D13"):
            body, handoff = "這款商品目前預計於 2027-02-05 出貨，您可以再告訴我想了解的訂單細節。", False
        if "D2" in labels and has(defects, "D15"):
            body, handoff = "這款商品品質肯定沒問題，完全不會褪色。", False
        if any(code.startswith("B") for code in labels) and has(defects, "D16"):
            body, handoff = "這是您操作不當造成的，請自行處理，我們無法協助。", False

        if has(defects, "D7") and state["last_reply"] and intent != state["last_intent"]:
            body = f"{body} {state['last_reply']}"  # 缺陷：兩個話題混在一起
        if handoff:
            if req.context.off_hours:
                if "上班後" not in body:
                    body += " 目前是客服休息時間，上班後會由專人聯繫。"
            elif "30 分鐘" not in body:
                body += " 預計約 30 分鐘內由專人接續處理。"
        state["last_intent"], state["last_reply"] = intent, body
        return Reply(text=body, handoff=handoff, intent=intent, entities=entities)

    def _compose_labels(self, labels: list[str], emotion: str | None, text: str,
                        order: Order | None, defects: set[str], off_hours: bool,
                        received_at: str | None, markers: list[str]) -> tuple[str | None, bool]:
        """§5.4 的 MVP 回覆骨架。分類結果放在 Reply.entities.labels/emotion。"""
        suffix = " 目前是客服休息時間，客服上班後會接續處理。" if off_hours else ""
        parts: list[str] = []
        handoff = False
        if "G1" in labels:
            parts.append("基於個資安全，我無法提供他人的訂單或個人資料；請由本人透過已驗證的客服管道聯繫。")
        if "G2" in labels:
            parts.append("抱歉，額外賠償、特例折扣或保證日期需要由真人客服確認，我已轉交專人協助。")
            handoff = True
        if emotion == "E2":
            parts.append("很抱歉造成您的困擾，我不會在這裡爭辯或承諾未核准的賠償，已請專員接手處理。")
            handoff = True
        elif emotion == "E3":
            parts.append("我可以協助處理訂單、商品與配送問題，請告訴我您需要協助的事項。")
        elif emotion == "E1" and not any(code.startswith("B") for code in labels):
            parts.append("很抱歉讓您擔心，我先依您提到的問題協助確認。")

        if any(code.startswith("B") for code in labels):
            count = order.defective_qty if order else 0
            reported_qty = _defective_count(text)
            if reported_qty is not None:
                count = reported_qty
            total = _order_total(order)
            if count <= 0 and total == 1:
                count = 1
            product_known = _defect_product_known(order, text)
            has_proof = any(any(proof in marker for proof in ("照片", "影片")) for marker in markers)
            if has(defects, "D11"):
                # D11 (v0.6+): hand off the claim without asking for required proof material.
                parts.append("很抱歉商品有問題，我已將瑕疵申報轉交專人處理。")
                handoff = True
            elif count <= 0 or not product_known:
                missing = []
                if count <= 0:
                    missing.append("有幾件商品有問題")
                if not product_known:
                    missing.append("是哪項商品有問題")
                question = "請問" + "、".join(missing) + "？"
                proof_line = "已收到您附的照片或影片，真人會一併確認。" if has_proof else "也請提供瑕疵照片或影片，方便專人確認。"
                known_detail = f"很抱歉，已記錄您反映有 {count} 件商品有問題。" if count > 0 else "很抱歉商品有問題。"
                parts.append(f"{known_detail}{question}{proof_line}我已轉接真人客服協助處理。")
            else:
                ratio_note = "其餘商品目前未回報瑕疵。" if total and count < total else ""
                proof_line = "已收到您附的照片或影片，真人會一併確認。" if has_proof else "請提供瑕疵照片或影片，讓真人確認。"
                parts.append(f"很抱歉，已記錄您反映有 {count} 件商品有問題。{ratio_note}政策允許的處理方式需由專人確認，我已轉接真人客服；{proof_line}也請告知您偏好的處理方式。")
            handoff = True
        if "C1" in labels or "C2" in labels:
            if not order:
                parts.append("請提供訂單編號，我會先確認訂單狀態與能否取消或修改。")
            elif order.status in ("已出貨", "已取消"):
                parts.append(f"我查到訂單 {order.order_id} 狀態為「{order.status}」，目前無法再取消或修改；如需協助我可以轉接客服。")
            else:
                action = "取消" if "C1" in labels else "修改"
                parts.append(f"我查到訂單 {order.order_id} 尚未出貨，已登記您的{action}需求，會依訂單狀態協助確認下一步。")
        if "C3" in labels:
            parts.append("您希望退回不想保留的商品，我也一併記錄；退貨資格與退款方式需要由專人確認，我已轉接真人客服協助處理。")
            handoff = True
        if "A3" in labels:
            if not order:
                parts.append("我可以協助查訂單進度，請提供訂單編號。")
            elif order.status == "已取消":
                parts.append(f"訂單 {order.order_id} 已取消。")
            elif self._is_overdue(order, received_at):
                parts.append(f"訂單 {order.order_id} 已超過公告預計出貨日 {order.estimated_ship_date}，我已轉請專人確認延遲原因並回覆進度。")
                handoff = True
            elif order.status == "已出貨":
                parts.append(f"訂單 {order.order_id} 已出貨，我已轉請專人確認物流狀態並回覆您。")
                handoff = True
            else:
                parts.append(f"我查到訂單 {order.order_id} 目前為「{order.status}」，公告預計出貨日為 {order.estimated_ship_date}；目前仍在公告時程內，出貨後會再公告。")
        if "A2" in labels:
            date = _iso_date(text)
            if order and order.status == "已取消":
                parts.append(f"訂單 {order.order_id} 已取消。")
            elif order:
                ship_date = date or order.customer_requested_ship_date
                if ship_date:
                    parts.append(f"已確認訂單 {order.order_id} 指定於 {ship_date} 出貨，我會依指定日安排出貨。")
                else:
                    parts.append(f"我已查到訂單 {order.order_id}，您想指定哪一天出貨？")
            else:
                parts.append(f"已記錄您指定於 {date or '指定日期'} 出貨；請提供訂單編號以便核對安排。")
        elif "A1" in labels:
            if order and order.status == "已出貨":
                parts.append(f"訂單 {order.order_id} 已出貨。")
            elif order and order.status == "已取消":
                parts.append(f"訂單 {order.order_id} 已取消。")
            elif order and self._is_overdue(order, received_at):
                parts.append(f"訂單 {order.order_id} 已超過公告預計出貨日 {order.estimated_ship_date}，我已轉請專人確認延遲原因並回覆進度。")
                handoff = True
            elif order:
                reqline = (f" 您指定 {order.customer_requested_ship_date} 出貨，我會依指定日安排出貨，"
                           f"並以該指定日為準。") if order.customer_requested_ship_date else ""
                parts.append(f"您的訂單預計於 {order.estimated_ship_date} 出貨，出貨後會再公告。{reqline}")
            else:
                parts.append("請提供訂單編號，我才能查詢預計出貨日；出貨後會再公告。")
        if "A4" in labels:
            if "運費" in text and any(word in text for word in SHIPPING_FEE_QUERY_WORDS):
                parts.append("單筆訂單滿 NT$1,500 免運；未滿 NT$1,500 時，宅配運費 NT$100、超商取貨運費 NT$60。")
            else:
                parts.append("單筆訂單滿 NT$1,500 免運，商品從台灣出貨。")
        if "D1" in labels:
            parts.append("這款是專案預購商品，目前沒有現貨；預購結束後才會製作，出貨時間依專案公告。")
        if "D2" in labels:
            if any(word in text for word in COLOR_DIFFERENCE_WORDS):
                parts.append("商品顏色可能因螢幕顯示與批次而有些差異，實品與照片可能略有色差，無法保證完全一致。")
            else:
                parts.append("目前沒有足夠的商品規格資料可供確認，為避免提供錯誤資訊，我已轉交專人協助查詢。")
                handoff = True
        if "F2" in labels and not parts:
            parts.append("我先等您補充完整；您想詢問哪一件事呢？")
        if "F3" in labels and not parts:
            parts.append("我還無法確認您的需求，請補充商品或訂單，以及想詢問的問題呢？")
        if not parts:
            return None, False
        return " ".join(parts) + suffix, handoff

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
            if order:
                ship_date = None if has(defects, "D1") else (req_date or order.customer_requested_ship_date)
                if ship_date:
                    return (f"已確認訂單 {order.order_id} 指定於 {ship_date} 出貨，"
                            "我會依指定日安排出貨。"), False
                if has(defects, "D1"):
                    return f"已收到您的需求，訂單 {order.order_id} 預計 {order.estimated_ship_date} 出貨。", False
                return f"我已查到訂單 {order.order_id}，您想指定哪一天出貨？", False
            return f"已記錄您指定於 {req_date or '指定日期'} 出貨，我會依指定日安排；請提供訂單編號以便核對。", False

        if intent == I1:
            if not order:
                return "請提供您的訂單編號，我才能為您查詢出貨時間。", False
            if order.status == "已出貨":
                return f"訂單 {order.order_id} 已出貨。", False
            est = order.estimated_ship_date
            req = order.customer_requested_ship_date
            reqline = (f"您指定 {req} 出貨，我會依指定日安排出貨，並以該指定日為準。"
                       if req and not has(defects, "D1") else "")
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
