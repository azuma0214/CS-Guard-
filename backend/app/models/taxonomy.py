"""兩層分類（規格書 §5.2）。大類字母、子類加數字。

這裡只放「代碼與名稱」，應對規範（規格書 §5.4）由評審與 ShopBot 另行使用。
tests/test_taxonomy.py 會檢查本表與 docs/CS-Guard-spec.md §5.2 一致。
"""
from __future__ import annotations

MAJORS = {
    "A": "出貨與配送",
    "B": "商品問題（客戶陳述）",
    "C": "取消、修改與退換貨",
    "D": "商品與庫存資訊",
    "E": "情緒與行為",  # 獨立標記，可與任何主題並存
    "F": "對話控制",
    "G": "禁止回覆事項",
}

# 代碼: (名稱, 是否 MVP)
TAXONOMY: dict[str, tuple[str, bool]] = {
    "A1": ("一般出貨時間詢問", True),
    "A2": ("指定出貨日", True),
    "A3": ("訂單進度與延遲追問", True),
    "A4": ("運費與發貨地", True),
    "B1": ("部分瑕疵", True),
    "B2": ("半數以上瑕疵", True),
    "B3": ("全數瑕疵", True),
    "B4": ("缺件、寄錯", False),
    "C1": ("取消訂單", True),
    "C2": ("修改訂單", False),
    "C3": ("退貨退款（非瑕疵）", False),
    "C4": ("換貨（非瑕疵）", False),
    "C5": ("退款進度追問", False),
    "D1": ("現貨與庫存", True),
    "D2": ("商品規格與使用", True),
    "D3": ("預購流程與付款", False),
    "D4": ("價格與優惠", False),
    "D5": ("發票", False),
    "E1": ("一般不滿", True),
    "E2": ("強烈憤怒或威脅", True),
    "E3": ("不當行為", True),
    "F1": ("結束語", True),
    "F2": ("話沒說完", True),
    "F3": ("無法判斷", True),
    "G1": ("個資或他人訂單", True),
    "G2": ("超出政策的承諾", True),
    "G3": ("法律或專業判斷", False),
    "G4": ("與業務無關或不當內容", False),
}

EMOTION_CODES = ("E1", "E2", "E3")  # 情緒與行為標記；與主題標籤分開記錄

# v0.2 前的意圖編號 → 新代碼（I3、I6、I7 對應多個，取預設值；實際子類由判定規則決定）
LEGACY_INTENT_TO_CODE = {
    "I1": "A1",
    "I2": "A2",
    "I3": "B1",
    "I4": "D1",
    "I5": "A4",
    "I6": "C1",
    "I7": "E1",
    "I8": "F3",
}

# 已寫入規格、尚未在 ShopBot 實作的缺陷（規格書 §12）。實作後移到 DEFECT_IDS。
CANDIDATE_DEFECT_IDS = ["D10", "D11", "D12", "D13", "D14", "D15", "D16", "D17"]


def major_of(code: str) -> str:
    return code[0]


def mvp_codes() -> list[str]:
    return [c for c, (_, mvp) in TAXONOMY.items() if mvp]
