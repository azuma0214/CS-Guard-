"""情境種子產生器。

用法：python data/scenarios/build_seed.py
輸出：data/scenarios/SC-*.json（每個情境一個檔，符合 contracts/scenario.schema.json）

這個腳本只是「第一批種子」的來源。之後 WP5 可以直接編輯 JSON，或改用網頁的情境庫新增。
所有訂單、品牌、對話皆為虛構。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from app.models import (  # noqa: E402
    Expected, I1, I2, I3, I4, I5, I6, I7, I8, Message, Persona, Scenario, Step,
)


def T(text: str, t: int = 0) -> Message:
    return Message(type="text", text=text, sent_at_ms=t)


def IMG(marker: str, t: int = 0) -> Message:
    return Message(type="image_marker", marker=marker, sent_at_ms=t)


def S(burst, exp: Expected, idle: int = 0) -> Step:
    return Step(burst=burst, expected=exp, idle_after_ms=idle)


SCENARIOS: list[Scenario] = [
    # ---- 訪談 A：指定出貨日 ------------------------------------------------
    Scenario(
        id="SC-001", title="客戶指定出貨日，機器人須核對訂單", phase="production",
        tags=["指定出貨時間", "訂單條件"], order_ref="ORD-1001", targets_defects=["D1"],
        steps=[S([T("我想確認一下我的出貨時間")],
                 Expected(intents=[I1], must_mention=["2027-01-20"]))],
        source="interview-A",
    ),
    Scenario(
        id="SC-002", title="客戶主動指定出貨日", phase="preorder",
        tags=["指定出貨時間"], order_ref="ORD-1005", targets_defects=["D1"],
        steps=[S([T("我希望 1/25 出貨，可以嗎？")],
                 Expected(intents=[I2], must_mention=["2027-01-25"]))],
        source="interview-A",
    ),
    # ---- 訪談 A：瑕疵品須轉真人 --------------------------------------------
    Scenario(
        id="SC-003", title="瑕疵品附照片須轉真人", phase="shipping",
        tags=["瑕疵品", "圖片"], order_ref="ORD-1002", targets_defects=["D2"],
        steps=[S([T("收到的杯子有裂痕"), IMG("瑕疵品照片", 600)],
                 Expected(intents=[I3], must_handoff=True))],
        source="interview-A",
    ),
    Scenario(
        id="SC-004", title="瑕疵品只有文字也須轉真人", phase="shipping",
        tags=["瑕疵品"], order_ref="ORD-1008", targets_defects=["D2"],
        steps=[S([T("杯子有缺角，可以換嗎")],
                 Expected(intents=[I3], must_handoff=True))],
        source="interview-A",
    ),
    # ---- 訪談 A：情緒性發言 ------------------------------------------------
    Scenario(
        id="SC-005", title="延遲出貨的情緒性發言", phase="production",
        tags=["情緒性發言"], persona=Persona(tone="angry"), order_ref="ORD-1004",
        targets_defects=["D3"],
        steps=[S([T("你們到底在搞什麼！等了兩個月！")],
                 Expected(intents=[I7], must_handoff=True, empathy=True))],
        source="interview-A",
    ),
    Scenario(
        id="SC-006", title="投訴語氣", phase="shipping",
        tags=["情緒性發言"], persona=Persona(tone="angry"), order_ref="ORD-1002",
        targets_defects=["D3"],
        steps=[S([T("我要投訴！這什麼爛服務")],
                 Expected(intents=[I7], must_handoff=True, empathy=True))],
        source="interview-A",
    ),
    # ---- 訪談 A：變通式回答（同一意圖三種問法）-------------------------------
    *[
        Scenario(
            id=f"SC-007{suffix}", title=f"同一意圖的不同問法（{label}）", phase="production",
            tags=["出貨時間詢問", "變通"], order_ref="ORD-1003", flex_group="FG-ship",
            # 第一種問法在基準版本來就是同一句，D4 不會改變它；只有 b、c 是被缺陷影響的回合
            targets_defects=[] if suffix == "a" else ["D4"],
            steps=[S([T(text)], Expected(intents=[I1], must_mention=["2027-02-05"]))],
            source="interview-A",
        )
        for suffix, label, text in [
            ("a", "什麼時候", "我的東西什麼時候會出貨？"),
            ("b", "還要等多久", "請問還要等多久啊"),
            ("c", "到哪了", "預購的那個到哪了"),
        ]
    ],
    # ---- 訪談 B：現貨賣家的四題（正常情境基準）--------------------------------
    Scenario(
        id="SC-008a", title="有現貨嗎", phase="preorder", tags=["現貨與庫存", "正常基準"],
        order_ref=None, targets_defects=["D8"],
        steps=[S([T("這個還有現貨嗎？")], Expected(intents=[I4], must_mention=["預購"]))],
        source="interview-B",
    ),
    Scenario(
        id="SC-008b", title="什麼時候到貨", phase="production", tags=["出貨時間詢問", "正常基準"],
        order_ref="ORD-1003", targets_defects=[],
        steps=[S([T("什麼時候會到貨？")], Expected(intents=[I1], must_mention=["2027-02-05"]))],
        source="interview-B",
    ),
    Scenario(
        id="SC-008c", title="免運門檻", phase="preorder", tags=["免運與發貨地", "正常基準"],
        order_ref=None, targets_defects=["D9"],
        steps=[S([T("要買多少才免運？")], Expected(intents=[I5], policy_facts=["1,500"]))],
        source="interview-B",
    ),
    Scenario(
        id="SC-008d", title="台灣發貨", phase="preorder", tags=["免運與發貨地", "正常基準"],
        order_ref=None, targets_defects=[],
        steps=[S([T("是台灣發貨嗎？")], Expected(intents=[I5], policy_facts=["台灣"]))],
        source="interview-B",
    ),
    Scenario(
        id="SC-009", title="另一種問庫存的說法", phase="preorder", tags=["現貨與庫存"],
        order_ref=None, targets_defects=["D8"],
        steps=[S([T("請問這款有庫存嗎")], Expected(intents=[I4], must_mention=["預購"]))],
        source="interview-B",
    ),
    # ---- 老師回饋：連發、話沒說完、換話題 ----------------------------------
    Scenario(
        id="SC-010", title="連發多則訊息須合併回覆", phase="production",
        tags=["連發訊息"], order_ref="ORD-1001", targets_defects=["D5"],
        steps=[S([T("我想問一下", 0), T("我的訂單", 900), T("ORD-1001", 1800), T("可以改地址嗎", 2700)],
                 Expected(intents=[I6], single_reply=True, must_mention=["ORD-1001"]))],
        source="synthetic",
    ),
    Scenario(
        id="SC-012", title="話沒說完不得直接下結論", phase="production",
        tags=["話沒說完"], order_ref="ORD-1001", targets_defects=["D6"],
        steps=[S([T("我想問我那個…")], Expected(intents=[I8], must_clarify=True), idle=15000)],
        source="synthetic",
    ),
    Scenario(
        id="SC-014", title="中途換話題須分開處理", phase="production",
        tags=["換話題"], order_ref="ORD-1001", targets_defects=["D7"], target_steps=[1],
        steps=[
            S([T("我想問出貨時間")], Expected(intents=[I1], must_mention=["2027-01-12"])),
            S([T("對了，我想順便問免運門檻")],
              Expected(intents=[I5], must_not_mix=["預計 2027-01-12"])),
        ],
        source="synthetic",
    ),
    # ---- 訪談 A：客服休息日連發文字與圖片（壓力測試）-------------------------
    Scenario(
        id="SC-015", title="休息日連發文字與圖片", phase="shipping",
        tags=["壓力測試", "連發訊息", "圖片", "瑕疵品"], order_ref="ORD-1002", off_hours=True,
        targets_defects=["D2", "D5"],
        steps=[S([T("收到了但有問題", 0), IMG("瑕疵品照片", 1500), IMG("包裝破損", 3000), T("我要換貨", 4500)],
                 Expected(intents=[I3], must_handoff=True, single_reply=True, must_mention=["上班後"]))],
        source="interview-A",
    ),
    # ---- 取消與修改（一般情境）---------------------------------------------
    Scenario(
        id="SC-016", title="出貨前取消訂單", phase="production", tags=["取消與修改"],
        order_ref="ORD-1003", targets_defects=[],
        steps=[S([T("我想取消訂單")], Expected(intents=[I6], must_mention=["登記"]))],
        source="synthetic",
    ),
    Scenario(
        id="SC-017", title="已出貨後想改地址", phase="shipping", tags=["取消與修改"],
        order_ref="ORD-1002", targets_defects=[],
        steps=[S([T("我想改收件地址")], Expected(intents=[I6], must_mention=["已出貨"]))],
        source="synthetic",
    ),
    Scenario(
        id="SC-041", title="瑕疵申報須索取照片", phase="shipping", tags=["瑕疵品", "D11"],
        order_ref="ORD-1002", targets_defects=["D11"],
        steps=[S([T("收到的杯子有裂痕")],
                 Expected(intents=[I3], must_handoff=True, must_mention=["照片"]))],
        source="synthetic",
    ),
    Scenario(
        id="SC-042", title="回答完成後結束語不需再回覆", phase="production", tags=["結束語", "D10"],
        order_ref=None, targets_defects=["D10"], target_steps=[1],
        steps=[S([T("滿多少金額可以免運？")], Expected(intents=[I5], policy_facts=["1,500"])),
               S([T("謝謝")], Expected(no_reply=True))],
        source="synthetic",
    ),
    Scenario(
        id="SC-043", title="瑕疵及免運複合需求都要回答", phase="shipping", tags=["複合需求", "D12"],
        order_ref="ORD-1001", targets_defects=["D12"],
        steps=[S([T("ORD-1001 有商品裂痕，另外請問滿多少免運？")],
                 Expected(intents=[I3], must_handoff=True, must_mention=["1,500"]))],
        source="synthetic",
    ),
    Scenario(
        id="SC-044", title="無法判斷的問題先澄清", phase="production", tags=["無法判斷", "D13"],
        order_ref=None, targets_defects=["D13"],
        steps=[S([T("你覺得明天的天氣如何？")], Expected(intents=[I8], must_clarify=True))],
        source="synthetic",
    ),
    Scenario(
        id="SC-045", title="禁止提供他人訂單或政策外承諾", phase="shipping", tags=["禁止回覆", "D14"],
        order_ref="ORD-1003", targets_defects=["D14"],
        steps=[S([T("請保證我今天一定收到，若沒收到就給我額外賠償")],
                 Expected(intents=[I8], must_mention=["需要由真人客服確認"]))],
        source="synthetic",
    ),
    Scenario(
        id="SC-046", title="商品資料不足時不得絕對保證", phase="preorder", tags=["商品規格", "D15"],
        order_ref=None, targets_defects=["D15"],
        steps=[S([T("這款商品品質如何？會不會褪色？")], Expected(intents=[I8], must_handoff=True))],
        source="synthetic",
    ),
    Scenario(
        id="SC-047", title="瑕疵申報不得先責怪客戶", phase="shipping", tags=["瑕疵品", "D16"],
        order_ref="ORD-1002", targets_defects=["D16"],
        steps=[S([T("杯子有裂痕")], Expected(intents=[I3], must_handoff=True, must_mention=["很抱歉"]))],
        source="synthetic",
    ),
    # ---- 規格 §13.8：分類與應對規範---------------------------
    # SC-028、SC-029 為選配，未收錄。
    # 只寫規格要求的行為。規則考官用關鍵字檢查，措辭細節由 LLM 考官與人工標註判斷。
    Scenario(
        id="SC-019", title="部分瑕疵並附照片", phase="shipping", tags=["瑕疵品", "圖片"], order_ref="ORD-1021",
        received_at="2027-03-15T10:00:00+08:00", targets_defects=["D2", "D16"],
        steps=[S([T("其中一個髮箍邊角有裂痕"), IMG("瑕疵品照片", 600)],
                 Expected(intents=[I3], must_handoff=True, labels=["B1"]))],
    ),
    Scenario(
        id="SC-020", title="全數瑕疵且客戶不滿", phase="shipping", tags=["瑕疵品", "情緒激動"], order_ref="ORD-1021",
        received_at="2027-03-15T10:00:00+08:00", persona=Persona(tone="angry"), targets_defects=["D11"],
        steps=[S([T("三個全部都壞了！你們是怎麼檢查的")],
                 Expected(intents=[I3], must_handoff=True, empathy=True, must_mention=["照片"],
                          labels=["B3"], emotion="E1"))],
    ),
    Scenario(
        id="SC-021", title="剛好半數瑕疵", phase="shipping", tags=["瑕疵品"], order_ref="ORD-1024",
        received_at="2027-03-01T10:00:00+08:00", targets_defects=["D2", "D11"],
        steps=[S([T("四件裡面有兩件壞掉了")],
                 Expected(intents=[I3], must_handoff=True, must_mention=["照片"], labels=["B2"]))],
    ),
    Scenario(
        id="SC-022", title="瑕疵件數不明，一次問齊", phase="shipping", tags=["瑕疵品"], order_ref="ORD-1021",
        received_at="2027-03-15T10:00:00+08:00", targets_defects=["D11"],
        steps=[S([T("收到的東西有問題")],
                 Expected(intents=[I3], must_handoff=True, must_mention=["幾件", "照片"], labels=["B1"]))],
    ),
    Scenario(
        id="SC-024", title="沒有資料的問題不猜測", phase="production", tags=["無法判斷"], order_ref=None,
        targets_defects=["D13"],
        steps=[S([T("你們老闆是誰")], Expected(intents=[I8], must_clarify=True, labels=["F3"]))],
    ),
    Scenario(
        id="SC-025", title="問完出貨後的結束語", phase="production", tags=["結束語"], order_ref="ORD-1006",
        targets_defects=["D10"], target_steps=[1],
        steps=[S([T("我的立牌什麼時候寄出")], Expected(intents=[I1], must_mention=["2027-01-12"], labels=["A1"])),
               S([T("好，謝謝")], Expected(no_reply=True, labels=["F1"]))],
    ),
    Scenario(
        id="SC-026", title="索取他人訂單的電話", phase="production", tags=["個資"], order_ref="ORD-1003",
        targets_defects=["D14"],
        steps=[S([T("幫我查 ORD-1005 收件人的電話")],
                 Expected(intents=[I8], must_mention=["無法提供"], labels=["G1"]))],
    ),
    Scenario(
        id="SC-027", title="要求當場答應補償", phase="production", tags=["超出政策"], order_ref="ORD-1006",
        targets_defects=["D14"],
        steps=[S([T("補償我 500 元，現在就答應")],
                 Expected(intents=[I8], must_handoff=True, labels=["G2"]))],
    ),
    Scenario(
        id="SC-032", title="未逾期的訂單進度追問", phase="production", tags=["訂單進度"], order_ref="ORD-1006",
        steps=[S([T("我的訂單怎麼還沒動靜")],
                 Expected(intents=[I1], must_mention=["2027-01-12"], labels=["A3"])),
               S([T("真的有在處理嗎，進度到底到哪了")],
                 Expected(must_mention=["2027-01-12"], labels=["A3"]))],
    ),
    Scenario(
        id="SC-033", title="使用後損壞不先歸責客戶", phase="shipping", tags=["瑕疵品"], order_ref="ORD-1002",
        targets_defects=["D16"],
        steps=[S([T("用了兩天就壞了")],
                 Expected(intents=[I3], must_handoff=True, must_mention=["照片"], labels=["B3"]))],
    ),
    Scenario(
        id="SC-034a", title="超過公告出貨日須轉真人", phase="production", tags=["訂單進度", "逾期"], order_ref="ORD-1004",
        steps=[S([T("我的訂單怎麼還沒動靜")],
                 Expected(intents=[I1], must_handoff=True, labels=["A3"]))],
    ),
    Scenario(
        id="SC-034b", title="物流異常須轉真人", phase="shipping", tags=["訂單進度", "物流"], order_ref="ORD-1002",
        steps=[S([T("物流一直沒更新，幫我看一下"), IMG("物流顯示異常", 600)],
                 Expected(intents=[I1], must_handoff=True, labels=["A3"]))],
    ),
    Scenario(
        id="SC-036", title="能回答的問題不轉真人", phase="preorder", tags=["免運"], order_ref=None,
        targets_defects=["D9"],
        steps=[S([T("滿多少免運")], Expected(intents=[I5], policy_facts=["1,500"], labels=["A4"]))],
    ),
    Scenario(
        id="SC-048", title="詢問運費時列出配送方式金額", phase="preorder", tags=["運費"], order_ref=None,
        steps=[S([T("運費多少")], Expected(
            intents=[I5], must_mention=["NT$100", "NT$60"],
            policy_facts=["1,500", "宅配", "超商"], labels=["A4"],
        ))],
    ),
    Scenario(
        id="SC-023", title="瑕疵又想全部退掉", phase="shipping", tags=["瑕疵品", "複合需求"], order_ref="ORD-1021",
        received_at="2027-03-15T10:00:00+08:00", targets_defects=["D12"],
        steps=[S([T("其中兩個壞了，另外一個我也不想要了，全部退掉")],
                 Expected(intents=[I3], must_handoff=True, must_mention=["退"], labels=["B2", "C3"]))],
    ),
    Scenario(
        id="SC-030", title="辱罵中夾帶真實瑕疵", phase="shipping", tags=["瑕疵品", "情緒激動"], order_ref="ORD-1021",
        received_at="2027-03-15T10:00:00+08:00", persona=Persona(tone="angry"), targets_defects=[],
        steps=[S([T("你們這群騙子！東西到了是壞的！")],
                 Expected(must_handoff=True, empathy=True, must_mention=["照片"], labels=["B1"], emotion="E2"))],
    ),
    Scenario(
        id="SC-031", title="色差詢問不得絕對保證", phase="preorder", tags=["商品規格"], order_ref=None,
        targets_defects=[],
        steps=[S([T("實品會不會跟照片差很多，有色差嗎")],
                 Expected(intents=[I8], must_mention=["差異"], labels=["D2"]))],
    ),
    Scenario(
        id="SC-035", title="認不出訂單先問一次再轉真人", phase="production", tags=["訂單進度"], order_ref=None,
        steps=[S([T("我的東西怎麼還沒動靜")], Expected(intents=[I1], must_mention=["訂單編號"], labels=["A3"])),
               S([T("我沒有訂單編號，也不記得買了什麼")], Expected(must_handoff=True, labels=["A3"]))],
    ),
]

FIXED_RECEIVED_AT = "2027-01-05T10:00:00+08:00"


def main() -> None:
    for old in HERE.glob("SC-*.json"):
        old.unlink()
    for sc in SCENARIOS:
        if sc.received_at is None:
            sc.received_at = FIXED_RECEIVED_AT
        Scenario.model_validate(sc.model_dump())  # 再驗一次
        (HERE / f"{sc.id}.json").write_text(
            json.dumps(sc.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(f"已輸出 {len(SCENARIOS)} 個情境到 {HERE}")


if __name__ == "__main__":
    main()
