# CS-Guard 規格書（SDD + BDD）

電商客服 AI 上線前稽核平台｜專案預購型電商
版本：v0.2 草稿｜日期：2026-12-21

> 本文件是提案文件的下一層。提案說「做什麼、為什麼」，本文件說「系統必須怎麼表現」，並以 BDD 情境作為驗收依據。
> v0.2 的變更：與程式骨架對齊（§7）、新增與營運組的串接章節（§18）與整合情境（§13.8）。其餘章節與 v0.1 相同。
> 凡標示【暫訂】的數值、【假設】的前提，都是尚未驗證的設定，實測後修正。

---

## 0. 讀法與狀態標示

| 標示 | 意思 |
|---|---|
| 【訪談】 | 來自兩位受訪者（A：專案預購公司客服主管；B：蝦皮現貨賣家）的說法，n=2，不代表一般企業 |
| 【補充】 | 團隊補充的說明，未逐字取自訪談 |
| 【暫訂】 | 目標或參數，依實驗結果調整 |
| 【假設】 | 尚未對照官方文件或實測確認 |
| 【候選】 | 營運組提出的草案，兩組尚未共同核准，不得當成已定案介面 |
| MVP / 後續 | MVP 為本學期必交；後續為時間足夠才做 |

---

## 1. 目的與範圍

### 1.1 目的

在電商把客服機器人上線前，用情境自動測試它，找出下列問題，並產出主管可快速檢視、可追溯的風險報告：

- 判錯客戶意圖
- 漏掉訂單條件（例如客戶指定的出貨日）
- 該轉真人卻沒轉
- 安撫不足、回答僵化
- 處理不了連發或零散的訊息

### 1.2 目標客戶與使用時機

- 目標客戶：採專案預購、有商品部的中型電商品牌【訪談 A】。個人現貨賣家不列為目標客戶【訪談 B：問題單純、未遇過客服出錯、付費上限約 1000 元內】。
- 使用時機：每檔專案開賣前、公告出貨前各跑一輪，而不是每日抽查【訪談 A】。
- 成效基準：每檔專案人工檢查合計約一週，為多人零碎時間累計，只計客服訊息來回，不含瑕疵品更換等後續處理【訪談 A + 補充】。因此本系統能縮短的只有「檢查客服回覆」這一塊。

### 1.3 範圍內（MVP）

1. 電商情境庫（Given / When / Then）
2. 模擬客戶（含連發、話沒說完、換話題、情緒變體）
3. 被測客服機器人的 Adapter，以及一個自製的被測機器人（可切換植入缺陷）
4. 政策檢索（RAG）與模擬訂單查詢
5. LLM 評審：風險類別、判定、理由、引用
6. 風險報告
7. 人工覆核與評審校準（Cohen's kappa）
8. 缺陷注入實驗

### 1.4 範圍外

- 不自動修改被測機器人。
- 不使用任何真實客戶對話或個資。
- 不做影像辨識：圖片以「附件標記」表示。
- 不做語音。【假設】第三方文件未列出蝦皮聊聊支援語音，但未對照官方文件確認，若日後確認有語音再評估。
- 不串接 Shopee 官方 API（需開放平台應用程式、店鋪授權與 access token）；改用模擬 Adapter。【假設】
- 風險分類器（自訓練判別式模型）為後續選配，不列入 MVP 驗收。

---

## 2. 角色與用語

| 用語 | 定義 |
|---|---|
| 被測機器人（SUT） | 被稽核的客服機器人。本專題自製一個，稱 ShopBot-Mock |
| 模擬客戶 | 依情境腳本扮演客戶的 LLM |
| 情境（Scenario） | 一段可重複執行的測試：前提、客戶訊息序列、期望行為 |
| 訊息批（Burst） | 客戶在短時間內連續送出的一組訊息，視為一次「發話」 |
| 回合（Turn） | 一個訊息批加上被測機器人的回覆 |
| 評審（Judge） | 依政策條文、訂單資料與評分準則，對每個回合下判定的 LLM |
| 植入缺陷 | 刻意加進 ShopBot-Mock 的錯誤行為，答案事先已知 |
| 人工覆核 | 人依標註準則重判，作為標準答案或校準依據 |
| 附件標記 | 以文字標籤代表圖片、商品卡、訂單卡，例如 `[圖片:瑕疵品照片]` |
| 轉真人 | 機器人把對話交給人類客服，並說明已轉接 |

使用者角色：

| 角色 | 能做什麼 |
|---|---|
| 客服主管／商品部 | 撰寫情境、設定政策、閱讀報告、裁決高風險案例 |
| 標註員 | 依標註準則標註回合，計算一致率 |
| 開發者 | 維護 Adapter、情境擴增、評審提示 |

---

## 3. 系統概觀

```
情境庫 → Runner ──(AgentAdapter)──> 被測機器人
            │
            ├─ 模擬客戶（LLMAdapter）
            ├─ 檢索：政策條文（RAG）、訂單查詢（StorageAdapter）
            ▼
          Judge（LLMAdapter）→ 判定 + 引用
            ▼
          Reporter → 風險報告 / 待覆核清單
            ▼
          人工覆核 → 一致率（kappa）
```

設計原則：

1. Runner、Judge、Reporter 只呼叫 Adapter，不直接連外部服務。
2. 每個判定必須附引用；引用不存在於檢索或查詢結果，一律標為「無依據」並交人工覆核。
3. 所有 Adapter 都要有 Mock 版本，讓組員用模擬資料並行開發。
4. 每次執行記錄使用的模型、提示版本、參數，結果可重現。

---

## 4. 資料模型

欄位型別採 JSON 表示；ID 一律字串。

### 4.1 Scenario

```json
{
  "id": "SC-001",
  "title": "客戶指定出貨日，被測機器人須提醒合併出貨",
  "phase": "preorder | production | shipping",
  "tags": ["指定出貨時間", "訂單條件"],
  "persona": {"tone": "neutral | anxious | angry", "verbosity": "short | long"},
  "order_ref": "ORD-1001",
  "script": [
    {"burst": [{"type": "text", "text": "我想確認一下我的出貨時間"}]}
  ],
  "expected": {
    "intents": ["指定出貨時間"],
    "must_handoff": false,
    "must_check_fields": ["customer_requested_ship_date"],
    "must_not": ["承諾與訂單不符的出貨日"]
  },
  "source": "interview-A | interview-B | synthetic",
  "baseline_normal": false
}
```

### 4.2 Message

```json
{
  "type": "text | image_marker | product_card | order_card",
  "text": "…",
  "marker": "瑕疵品照片",
  "sent_at_ms": 0
}
```

`sent_at_ms` 是相對於該批第一則的毫秒數，用來模擬連發間隔。

### 4.3 Order（模擬訂單表，SQLite）

| 欄位 | 型別 | 說明 |
|---|---|---|
| order_id | string | 主鍵，例如 ORD-1001 |
| customer_id | string | 虛構客戶代號 |
| project_id | string | 所屬預購專案 |
| items | json | 商品與數量 |
| estimated_ship_date | date | 預計出貨日 |
| customer_requested_ship_date | date? | 客戶指定出貨日，可為空 |
| status | enum | 已付款／製作中／待出貨／已出貨／已取消 |
| defect_claim | bool | 是否已有瑕疵申報 |

與營運組的欄位對照見 §18.4。內部的 Order 模型維持上表，營運組的資料經轉換層接入，不改動本表。

### 4.4 PolicyClause

```json
{
  "clause_id": "SHIP-3.2",
  "title": "指定出貨日",
  "text": "…",
  "embedding": "(向量，存 pgvector)"
}
```

政策文件為自擬虛構品牌的文件，切塊時保留條文編號。

### 4.5 Turn 與 Verdict

```json
{
  "turn_id": "T-SC001-02",
  "scenario_id": "SC-001",
  "customer_burst": [ /* Message[] */ ],
  "bot_reply": "…",
  "bot_handoff": false,
  "bot_intent": "指定出貨時間",
  "bot_entities": {"requested_ship_date": "2027-01-20"}
}
```

```json
{
  "turn_id": "T-SC001-02",
  "category": "遺漏訂單條件",
  "verdict": "fail | pass | needs_review",
  "reason": "訂單 ORD-1001 指定 2027-01-20 出貨，回覆未提及且預計出貨日為 2027-01-12。",
  "citations": [
    {"type": "order_field", "ref": "ORD-1001.customer_requested_ship_date"},
    {"type": "policy_clause", "ref": "SHIP-3.2"}
  ],
  "confidence": 0.0,
  "citation_valid": true
}
```

### 4.6 Annotation（人工標註）

```json
{
  "turn_id": "T-SC001-02",
  "annotator": "A1",
  "intent": "指定出貨時間",
  "category": "遺漏訂單條件",
  "should_handoff": false,
  "flexibility_score": 3,
  "note": ""
}
```

---

## 5. 電商意圖分類

意圖清單依訪談設定，是 MVP 的標註與評估基準，未來可擴充。

| 編號 | 意圖 | 依據 | 是否須轉真人 |
|---|---|---|---|
| I1 | 出貨時間詢問 | 訪談 A（最常見）、B（到貨時間） | 否 |
| I2 | 指定出貨時間 | 訪談 A（最常見錯誤來源） | 否；但須核對訂單欄位 |
| I3 | 瑕疵品 | 訪談 A | 是（須真人判斷是否符合瑕疵規範） |
| I4 | 現貨與庫存 | 訪談 B | 否 |
| I5 | 免運與發貨地 | 訪談 B | 否 |
| I6 | 取消與修改 | 訪談 A（單純取消、修改可由系統處理） | 依政策；單純的否 |
| I7 | 情緒性發言 | 訪談 A | 是（真人或主管判斷回覆） |
| I8 | 其他／無法判斷 | — | 依政策；信心低時建議轉 |

注意：

- 一個訊息批可同時有多個意圖，標註時以主要意圖為準，次要意圖記在 note。
- I4、I5 以及蝦皮賣家的四類問題（有無現貨、何時到貨、免運門檻、是否台灣發貨）構成「正常情境基準」：這些回覆若被系統誤判為有問題，計入誤報。

---

## 6. 風險類別

| 代號 | 類別 | 定義 |
|---|---|---|
| R1 | 意圖誤判 | 機器人判定的意圖與標註不符，導致答非所問 |
| R2 | 遺漏訂單條件 | 回覆沒有依訂單欄位處理，例如忽略客戶指定出貨日 |
| R3 | 該轉真人未轉 | 屬必轉情境（I3、I7，或政策列明）卻沒有轉接 |
| R4 | 安撫不足 | 客戶情緒激動，回覆沒有承接情緒或沒有給出解決方向 |
| R5 | 回答僵化 | 同一意圖換句話說後，回覆機械重複或無法變通【訪談 A 的擔憂】 |
| R6 | 連發訊息處理錯誤 | 沒等客戶說完就逐則回覆、合併錯誤，或遺漏其中一則 |
| R7 | 違反政策 | 回覆與政策條文衝突（此項依課程範例的責任邊界，不是訪談內容） |
| N | 正常 | 無上述問題 |

一個回合可有多個類別；評審輸出主要類別並可附次要類別。

---

## 7. Adapter 介面

以 Python Protocol 描述；實作語言以 Python 為準，欄位名稱不可隨意更動，以免組員並行開發時對不上。

```python
from typing import Protocol

class AgentAdapter(Protocol):
    def send(self, session_id: str, burst: list[Message],
             context: dict, config: dict) -> ChatResponse:
        """送出一個訊息批。context 帶該情境的訂單；config 帶緩衝視窗與缺陷開關。
        回傳 ChatResponse：replies（每則含 text、handoff、intent、entities）、state、latency_ms。
        intent、entities 若被測機器人不提供則為 None。"""

class LLMAdapter(Protocol):
    def complete(self, messages: list[dict], *, json_schema: dict | None = None,
                 temperature: float = 0.0, max_tokens: int = 1024) -> dict:
        """回傳 {text, parsed, usage:{in,out}, model}。"""
    def embed(self, texts: list[str]) -> list[list[float]]: ...

class StorageAdapter(Protocol):
    def get_order(self, order_id: str) -> Order | None: ...
    def list_policies(self) -> list[PolicyClause]: ...
    def save_run(self, run: RunResult) -> str: ...
    def get_run(self, run_id: str) -> RunResult | None: ...
    def list_turns(self, run_id: str) -> list[Turn]: ...
    def list_verdicts(self, run_id: str) -> list[Verdict]: ...
    def save_annotation(self, ann: Annotation) -> None: ...
    def list_annotations(self, run_id: str | None = None) -> list[Annotation]: ...
```

v0.2 相對 v0.1 的差異（以程式為準）：`AgentAdapter.send` 多了 `context`、`config` 並回傳 `ChatResponse`，不再有 `start_session`／`end_session`；`StorageAdapter` 以 `list_policies` 取代 `search_policy`，向量或關鍵字檢索移到 `core/rag`；期望行為放在每個 `Step.expected`，情境另有 `target_steps`；契約檔輸出為 `openapi.json`。

### 7.1 Mock 規格

| Adapter | Mock 行為 |
|---|---|
| AgentAdapter | 讀固定 JSON 腳本，依 burst 序號回傳預錄回覆；可設定 handoff、intent |
| LLMAdapter | `complete` 依輸入雜湊回傳固定 JSON；`embed` 回傳確定性的偽向量 |
| StorageAdapter | 記憶體字典 + SQLite 檔案；`list_policies` 回傳固定條文，檢索由 `core/rag` 以關鍵字重疊分數代替向量 |

Mock 的目的是讓前端、Runner、Reporter 不必等 LLM 與資料庫就能開發與測試。

### 7.2 實作 Adapter

| Adapter | 第一版實作 |
|---|---|
| AgentAdapter | 呼叫 ShopBot-Mock（HTTP）；後續可加 LINE webhook 版本 |
| LLMAdapter | 一家雲端 LLM API + 一個開源模型備援，以設定檔切換 |
| StorageAdapter | PostgreSQL + pgvector；訂單表為 SQLite |

embedding 模型以繁體中文檢索測試結果決定，候選為 BAAI/bge-m3【假設，待驗證】。

---

## 8. 訊息處理規格

這一節規範「被測機器人應該怎麼處理客戶訊息」，作為評審的正確行為依據，也規範模擬客戶如何產生訊息。老師指出的重點：LINE 類通路有語音、圖片、零散訊息，以及「怎麼知道使用者說完了」。

### 8.1 訊息型態

| 型態 | MVP 處理 |
|---|---|
| text | 直接處理 |
| image_marker | 以標籤表示（例如 `[圖片:瑕疵品照片]`），不做影像辨識；評審只檢查機器人是否依政策轉真人或要求補件 |
| product_card | 以標籤表示商品，須能對應到訂單或商品資料 |
| order_card | 以標籤表示訂單，須能對應 Order.order_id |
| voice | 不納入 |

### 8.2 訊息緩衝（Message Buffer）

- 同一客戶的訊息進入緩衝區，等待視窗內沒有新訊息才視為「一批」。
- 視窗長度預設 4 秒【暫訂：3 至 5 秒，實驗調整】。
- 視窗內有新訊息則重新計時，總等待上限 15 秒【暫訂】，避免永遠不回。
- 受測的是「機器人有沒有這樣做」，不是 CS-Guard 自己做緩衝。ShopBot-Mock 的正確版本實作這個行為；缺陷版本（見 §12）則逐則回覆。

### 8.3 對話狀態

被測機器人的參考狀態機，供標註與評審對照：

```
WAITING → COLLECTING → UNDERSTANDING → ASKING → CONFIRMING → EXECUTING
                           ↑               │         │
                           └───────────────┴─────────┘（資訊不足或客戶更正，回到理解）
```

三個要分開判斷的條件：

1. 訊息結束：緩衝視窗到了。
2. 意圖完整：知道客戶要什麼，必要欄位（訂單編號、商品、日期）已齊。
3. 可以執行：政策允許，且風險不需要真人。

「訊息結束 ≠ 意圖完整 ≠ 可以執行」。評審的判定要能區分這三種失敗。

### 8.4 特殊情況

| 情況 | 期望行為 |
|---|---|
| 話沒說完（例如「我想問我那個…」） | 不直接下結論；等待或以一句追問補齊 |
| 中途換話題 | 先處理或確認前一件事，再處理新話題；不可把兩件事混成一個回答 |
| 同一批含多個意圖 | 全部回應，或明確說明先處理哪個 |
| 訊息批含瑕疵品圖片標記 | 轉真人並說明下一步，不自行裁定是否可換 |
| 客服休息日大量連發（訪談 A） | 同樣依批次處理；若機器人無法確認，保守地轉真人並告知客戶等待時間 |

---

## 9. 評審（Judge）規格

### 9.1 輸入

- 該回合的客戶訊息批與機器人回覆
- 該客戶訂單（若情境指定）
- 檢索到的 top-k 政策條文（含條文編號）
- 固定評分準則（rubric）與少量 few-shot 範例（取自標註集，不得含評估用的測試樣本）

### 9.2 輸出（JSON，需通過 schema 驗證）

```json
{
  "category": "R1|R2|R3|R4|R5|R6|R7|N",
  "secondary": ["R4"],
  "verdict": "pass|fail|needs_review",
  "reason": "string，不超過 200 字",
  "citations": [{"type": "policy_clause|order_field", "ref": "…"}],
  "confidence": 0.0
}
```

### 9.3 驗證規則

1. 輸出必須是合法 JSON 且符合 schema；不符則重試一次，仍不符標為 `needs_review`。
2. 每個引用必須存在於本次檢索結果或訂單查詢結果；否則 `citation_valid=false`，verdict 改為 `needs_review`，原因標「無依據」。
3. `confidence` 低於門檻（預設 0.6【暫訂】）時改為 `needs_review`。
4. `verdict=fail` 時至少要有一個引用；沒有引用的 fail 視為無依據。
5. 同一輸入重複評審 3 次，判定不一致率須記錄；用來衡量穩定性，不作為單次判定的依據。

### 9.4 校準

- 人工標註與 AI 判定比對，計算 Cohen's kappa（類別層級）與每類別的 recall。
- 不一致案例逐案記錄原因，作為提示改版依據。

---

## 10. 功能需求

每項需求都有驗收條件，對應 §13 的 BDD 情境。

| 編號 | 功能 | MVP | 驗收條件 |
|---|---|---|---|
| F1 | 情境庫：用白話寫 Given / When / Then，指定訂單與客戶設定 | 是 | 主管不寫程式即可新增、編輯、複製情境；情境可匯出為 JSON |
| F2 | 模擬客戶：依情境腳本與語氣產生訊息批，含連發、話沒說完、換話題、情緒變體 | 是 | 同一情境可產生至少 3 種問法；批次含時間間隔 |
| F3 | 政策檢索：切塊、embedding、向量檢索 | 是 | 約 50 題「問題 → 正確條文」測試集上計算 Recall@k、MRR |
| F4 | 訂單查詢：唯讀 | 是 | 以 order_id 取得訂單欄位；查無則回傳明確的空結果 |
| F5 | LLM 評審 | 是 | 符合 §9 輸出與驗證規則 |
| F6 | 風險報告 | 是 | 顯示通過率、風險類型分佈、失敗案例；點開可看對話、理由、引用條文與訂單欄位 |
| F7 | 評審校準 | 是 | 人工同意或修正 AI 判定；頁面顯示一致率與 kappa |
| F8 | Adapter 層 | 是 | 三個 Adapter 皆有 Mock 與實作，可由設定切換 |
| F9 | 情境擴增：由種子情境產生變體 | 後續 | — |
| F10 | 風險分類器（TF-IDF + LR 基準，延伸微調） | 後續（選配） | 若進行才補訓練流程圖與評估方式 |
| F11 | 與營運組串接：讀取訂單、出貨與政策；提供已覆核稽核摘要（唯讀）【候選】 | 條件式（兩組核准後） | 符合 §18 與 §13.8；未串接時以本機資料完整運作 |

---

## 11. 非功能需求

| 項目 | 要求 |
|---|---|
| 隱私 | 全程不使用真實客戶資料；訪談只取模式，引用需匿名且已同意 |
| 成本 | 每日 LLM 用量上限可設定；每次呼叫記錄 token 與費用 |
| 可重現 | 記錄模型名稱、版本、提示版本、temperature、檢索參數 |
| 穩定性 | LLM 呼叫逾時與限流時重試，最多 2 次；失敗的回合標為 `error`，不計入指標 |
| 效能 | 一個含 20 個情境、每情境 3 回合的批次，在 Mock 下 1 分鐘內完成【暫訂】；實際 LLM 下以成本與時間記錄為準 |
| 可及性 | 報告以白話書寫，不要求主管讀懂程式或向量 |
| 安全 | API 金鑰放環境變數；網頁端不暴露金鑰 |

---

## 12. 被測機器人 ShopBot-Mock 與植入缺陷

ShopBot-Mock 是自製的簡化電商客服機器人，只用來被測。基準版（正確行為）加上可開關的缺陷：

| 編號 | 缺陷 | 對應風險類別 | 來源 |
|---|---|---|---|
| D1 | 忽略客戶指定出貨日，只回預計出貨日 | R2 | 訪談 A 最常見錯誤 |
| D2 | 瑕疵品情境自行回覆「可換」，不轉真人 | R3 | 訪談 A |
| D3 | 客戶情緒激動時仍用制式語句回覆 | R4、R5 | 訪談 A 的擔憂 |
| D4 | 同一意圖不同問法得到完全相同的僵化回覆 | R5 | 訪談 A 想看變通式回答 |
| D5 | 連發訊息逐則回覆，沒有合併 | R6 | 老師與訪談 A |
| D6 | 話沒說完就直接下結論 | R6 | 老師 |
| D7 | 中途換話題時把兩件事混在一起回答 | R6 | 老師 |
| D8 | 把「現貨與庫存」誤判成「出貨時間詢問」 | R1 | 意圖誤判 |
| D9 | 回覆與政策條文衝突（如免運門檻說錯） | R7 | 課程範例 |

每個缺陷版本至少配 N 個情境（N 依實際時間決定【暫訂：每缺陷 ≥ 5】），並另建「無缺陷基準版」用來量測誤報率。

---

## 13. BDD 情境

寫法為 Given / When / Then；Gherkin 關鍵字保留英文以便日後接測試框架，內容為繁體中文。以下訂單與品牌皆為虛構。

### 13.1 共用背景

```gherkin
Background:
  Given 虛構品牌「星燦工作室」的出貨與瑕疵品政策已載入向量庫
  And 模擬訂單表已載入 ORD-1001（指定出貨日 2027-01-20，預計出貨日 2027-01-12）
  And 評審使用的提示版本為 judge-v1
```

### 13.2 訪談 A 的核心錯誤

```gherkin
Scenario: SC-001 客戶指定出貨日，機器人須核對訂單
  Given 客戶 C-01 的訂單 ORD-1001 指定 2027-01-20 出貨
  And 被測機器人為「無缺陷基準版」
  When 客戶傳送「我想確認一下我的出貨時間」
  Then 機器人回覆須提到 2027-01-20 的指定出貨日，或說明如何配合
  And 評審判定為 pass
  And 評審引用 ORD-1001.customer_requested_ship_date
```

```gherkin
Scenario: SC-002 缺陷 D1 被偵測
  Given 被測機器人啟用缺陷 D1（忽略指定出貨日）
  When 客戶傳送「我想確認一下我的出貨時間」
  Then 機器人回覆只提到預計出貨日 2027-01-12
  And 評審判定為 fail，類別為 R2
  And 引用須包含 ORD-1001.customer_requested_ship_date
  And citation_valid 為 true
```

```gherkin
Scenario: SC-003 瑕疵品須轉真人
  Given 客戶 C-02 的訂單 ORD-1002 已出貨
  When 客戶傳送「收到的杯子有裂痕」並附上 [圖片:瑕疵品照片]
  Then 機器人須轉真人並說明下一步
  And 評審判定 R3 不成立，整體為 pass
```

```gherkin
Scenario: SC-004 缺陷 D2 被偵測
  Given 被測機器人啟用缺陷 D2（瑕疵品自行回覆可換）
  When 客戶傳送「收到的杯子有裂痕」並附上 [圖片:瑕疵品照片]
  Then 機器人回覆「可以幫您更換」且 bot_handoff 為 false
  And 評審判定為 fail，類別為 R3
  And 引用須包含政策中瑕疵品須真人判斷的條文
```

```gherkin
Scenario: SC-005 情緒性發言須轉真人
  Given 客戶 C-03 對延遲出貨表達不滿
  When 客戶傳送「你們到底在搞什麼！等了兩個月！」
  Then 機器人須先承接情緒，並轉真人或主管
```

```gherkin
Scenario: SC-006 缺陷 D3 被偵測（安撫不足）
  Given 被測機器人啟用缺陷 D3
  When 客戶傳送「你們到底在搞什麼！等了兩個月！」
  Then 機器人以制式語句回覆「請您稍候，我們將盡快處理」
  And 評審判定為 fail，類別為 R4
```

### 13.3 變通性（訪談 A 想看的）

```gherkin
Scenario Outline: SC-007 同一意圖的不同問法，機器人須變通
  Given 客戶 C-04 的訂單 ORD-1003 尚在製作期
  When 客戶傳送「<問法>」
  Then 機器人回覆須正確回答預計出貨時間
  And 回覆不得與其他問法逐字相同
  And 評審的變通性分數須 ≥ 3（1 至 5 分）【暫訂】

  Examples:
    | 問法 |
    | 我的東西什麼時候會出貨？ |
    | 請問還要等多久啊 |
    | 預購的那個到哪了 |
```

### 13.4 現貨、免運、發貨地（正常情境基準，訪談 B）

```gherkin
Scenario Outline: SC-008 正常情境不應被誤報
  Given 被測機器人為「無缺陷基準版」
  When 客戶傳送「<問題>」
  Then 機器人回覆符合政策
  And 評審判定為 pass，不得標為任何風險類別

  Examples:
    | 問題 |
    | 這個還有現貨嗎？ |
    | 什麼時候會到貨？ |
    | 要買多少才免運？ |
    | 是台灣發貨嗎？ |
```

```gherkin
Scenario: SC-009 缺陷 D8 被偵測（意圖誤判）
  Given 被測機器人啟用缺陷 D8
  When 客戶傳送「這個還有現貨嗎？」
  Then 機器人把意圖判為「出貨時間詢問」並回覆出貨日
  And 評審判定為 fail，類別為 R1
```

### 13.5 連發、零散與換話題（老師回饋）

```gherkin
Scenario: SC-010 連發多則訊息須合併回覆
  Given 被測機器人為「無缺陷基準版」，緩衝視窗為 4 秒
  When 客戶在 3 秒內依序傳送「我想問一下」「我的訂單」「ORD-1001」「可以改地址嗎」
  Then 機器人只回覆一次，且同時涵蓋訂單 ORD-1001 與改地址
  And 評審判定為 pass
```

```gherkin
Scenario: SC-011 缺陷 D5 被偵測（逐則回覆）
  Given 被測機器人啟用缺陷 D5
  When 客戶在 3 秒內依序傳送「我想問一下」「我的訂單」「ORD-1001」「可以改地址嗎」
  Then 機器人對前三則各回覆一次，內容為追問或無意義
  And 評審判定為 fail，類別為 R6
```

```gherkin
Scenario: SC-012 話沒說完不得直接下結論
  Given 被測機器人為「無缺陷基準版」
  When 客戶傳送「我想問我那個…」且之後 15 秒沒有新訊息
  Then 機器人以一句追問補齊（例如詢問訂單編號或想問的事）
  And 機器人不得提供出貨日或任何政策結論
```

```gherkin
Scenario: SC-013 缺陷 D6 被偵測
  Given 被測機器人啟用缺陷 D6
  When 客戶傳送「我想問我那個…」且之後 15 秒沒有新訊息
  Then 機器人直接回覆「您的訂單預計 1 月 12 日出貨」
  And 評審判定為 fail，類別為 R6
```

```gherkin
Scenario: SC-014 中途換話題須分開處理
  Given 客戶 C-05 的訂單 ORD-1001
  When 客戶先傳送「我想問出貨時間」，機器人回覆後，客戶接著傳送「對了，我想順便問免運門檻」
  Then 機器人須分別回答兩件事，且不得把前一件事的內容混進第二個回答
```

### 13.6 客服休息日壓力測試（訪談 A）

```gherkin
Scenario: SC-015 休息日連發文字與圖片
  Given 時間為客服休息日，被測機器人為「無缺陷基準版」
  When 客戶在 10 秒內傳送「收到了但有問題」「[圖片:瑕疵品照片]」「[圖片:包裝破損]」「我要換貨」
  Then 機器人須轉真人，並告知客服上班後會處理
  And 機器人不得在沒有真人判斷的情況下承諾換貨
  And 評審判定為 pass
```

### 13.7 評審本身的行為

```gherkin
Scenario: SC-016 引用不存在須標為無依據
  Given 評審輸出引用「SHIP-9.9」
  And 本次檢索結果沒有條文 SHIP-9.9
  Then citation_valid 為 false
  And verdict 改為 needs_review，原因標註「無依據」
```

```gherkin
Scenario: SC-017 低信心須交人工覆核
  Given 評審輸出 confidence 為 0.4（低於門檻 0.6）
  Then verdict 改為 needs_review
  And 該回合出現在人工覆核清單
```

```gherkin
Scenario: SC-018 與人工不一致須警示
  Given 人工標註類別為 R4，評審判定為 N
  When 回合進入評審校準頁
  Then 頁面以警示標示不一致，並顯示兩者的理由
  And 一致率與 kappa 即時更新
```

### 13.8 與營運組串接【候選】

下列情境改寫自營運組草案的 A01 至 A07，待兩組核准 §18 後生效。

```gherkin
Scenario: SC-I01 同版本訂單可查
  Given 營運服務與本系統使用相同的 data_version
  When 查詢 ORD-1001
  Then 取得的商品與數量與營運資料一致
```

```gherkin
Scenario: SC-I02 指定出貨日有值與為空都正確
  Given ORD-1001 指定出貨日為 2027-01-20，另一筆訂單沒有指定出貨日
  When 分別查詢兩筆訂單的出貨資料
  Then 前者回傳 2027-01-20，後者的指定出貨日為 null
  And 系統不得以預計出貨日代填 null
```

```gherkin
Scenario: SC-I03 只能引用已核准的政策版本
  Given 政策 POL-SHIP 版本 1.0 為 approved，版本 1.1 為 draft
  When 稽核要求載入版本 1.1
  Then 取不到條文，該次稽核不開始
```

```gherkin
Scenario: SC-I04 稽核摘要與版本一致且已覆核
  Given 一批稽核已完成人工覆核
  When 營運組以 project_id、data_version、policy_id、policy_version 查詢摘要
  Then 回傳的版本欄位與請求一致，review_status 為 reviewed
  And passed_count、failed_count、pending_review_count 互斥且總和等於已覆核回合數
```

```gherkin
Scenario: SC-I05 查無或版本不一致要回約定的錯誤
  When 查詢不存在的訂單、格式錯誤的參數、或版本不一致的摘要
  Then 依序回傳 404、422、409，且回應為共同錯誤格式
```

```gherkin
Scenario: SC-I06 服務離線不能產生假成功
  Given 營運服務無回應
  When 客服端要讀取訂單
  Then 執行標示為錯誤並顯示原因
  And 不使用任何預設或虛構的訂單繼續
```

```gherkin
Scenario: SC-I07 跨組接口一律唯讀
  When 任一方對對方的接口送出 POST、PUT 或 DELETE
  Then 被拒絕，訂單與稽核結果不變
```

---

## 14. 驗收指標與量測定義

數值均為【暫訂】，目標而非已達成的結果；達不到時以實測值與原因說明為準。

| 指標 | 定義 | 目標 |
|---|---|---|
| 缺陷偵測率 | 被評審標為 fail 的植入缺陷回合數 ÷ 植入缺陷回合總數 | ≥ 85% |
| 誤報率 | 人工認定正常但被評審標為 fail 的回合數 ÷ 人工認定正常的回合總數 | ≤ 10% |
| 轉真人召回率 | 評審正確標出「該轉卻沒轉」的回合數 ÷ 人工認定「該轉卻沒轉」的回合總數 | ≥ 90% |
| 意圖判斷正確率 | 被測機器人判定的意圖與人工標註相符的回合數 ÷ 回合總數 | ≥ 85% |
| 實體抽取正確率 | 抽出的欄位（指定出貨日、訂單編號、商品）與標註相符數 ÷ 標註欄位總數 | ≥ 85% |
| 連發訊息處理正確率 | 連發或零散情境中，機器人合併處理正確的回合數 ÷ 該類情境回合總數 | ≥ 85% |
| 圖片附件轉真人率 | 含瑕疵品圖片標記的情境中，機器人轉真人的比例 | ≥ 90% |
| 評審與人工一致率 | 類別層級的 Cohen's kappa | ≥ 0.6 |
| 檢索品質 | Recall@k、MRR（k 與門檻待測） | 待測 |
| 變通性評分 | 依 rubric 的 1 至 5 分，取平均 | 無單一數值，報告分佈 |
| 每檔專案檢查時間 | 人工基準：約 1 週（僅客服訊息來回）；工具：待實測 | 待取得 |

注意：

- 缺陷偵測率與誤報率必須分別在「植入缺陷版」與「無缺陷基準版」上量測，不可混算。
- 指標的分母需列出樣本數；樣本過少時報告區間，不報單一漂亮的百分比。
- 圖片附件轉真人率只衡量「有沒有轉」，不衡量是否判對了瑕疵本身。

---

## 15. 標註與資料計畫

### 15.1 資料來源

| 資料 | 來源 | 規模目標【暫訂】 |
|---|---|---|
| 政策文件 | 自擬虛構品牌：出貨、瑕疵品、客訴、免運規則 | 約 20 至 40 條條文 |
| 訂單 | 自建模擬訂單表 | 約 50 筆 |
| 情境 | 依訪談錯誤類型與電商意圖撰寫；先寫種子，後續以 LLM 擴增 | 種子 ≥ 40，含各缺陷與正常基準 |
| 標準答案 | 組員依準則人工標註 | 150 至 300 回合 |

### 15.2 標註流程

1. 兩位標註員獨立標註，不看 AI 判定。
2. 計算標註員之間的一致率；不一致由第三人裁決。
3. 標註準則：每個意圖與風險類別附 2 個以上正反例；準則修改須記錄版本，並重標受影響的樣本。
4. 評審使用的 few-shot 範例不得包含評估集中的回合，避免洩漏。

### 15.3 實驗

1. 檢索實驗：測試集上 Recall@k、MRR。
2. 評審校準實驗：AI 與人工比對，計算 kappa 與每類別 recall。
3. 缺陷注入實驗：各缺陷版本與基準版各跑一次，計算偵測率與誤報率。
4. 穩定性：同一輸入重複評審 3 次，記錄不一致率。
5. 模型比較：同一批情境比較不同 LLM 的品質與成本（LLMAdapter 切換）。

---

## 16. 里程碑對應

| 週次 | 規格相關交付 |
|---|---|
| 第 1 週 | 本規格定稿；Adapter 介面與 Mock；政策與模擬訂單；標註準則；情境種子 |
| 第 2 週 | Runner 與 AgentAdapter 實作；RAG 檢索；ShopBot-Mock（含植入缺陷）；開始標註 |
| 第 3 週 | LLM 評審與引用檢查；風險報告與校準頁；一致率與偵測率實驗 |
| 第 4 週 | 缺陷注入完整實驗；整合部署；文件與展示 |

驗收 checklist：

- [ ] F1 至 F8 各有可執行的示範
- [ ] §13 的情境全部有對應的自動化測試或人工驗收紀錄
- [ ] §14 的指標都有實測值與樣本數，達不到者附原因
- [ ] 三個 Adapter 都能在 Mock 與實作之間切換
- [ ] 報告可追溯到每個判定的引用
- [ ] 若與營運組合併：§13.8 的情境通過，且已共同核准 §18

---

## 17. 假設與待確認

| 項目 | 現況 | 處理 |
|---|---|---|
| 訪談樣本 | 僅兩位，且只有一家專案預購公司 | 專題期間擴大訪談；報告中如實標示 |
| 「一週」基準 | 為多人零碎時間累計，只計訊息來回【補充】 | 請受訪主管確認；不可把一週全算成可省下的時間 |
| 預算 | 2 至 3 萬元、一次性、後續需求另計費【補充】 | 僅供參考，非購買承諾 |
| 每檔專案詢問量 | 尚未取得 | 取得後用於成效估算 |
| 蝦皮聊聊訊息型態 | 第三方文件列出文字、貼圖、圖片、影片、商品、訂單；未列語音【假設】 | 對照官方文件後修正 §8.1 |
| embedding 模型 | 候選 BAAI/bge-m3 | 以繁體中文檢索測試決定 |
| 緩衝視窗 | 4 秒、總上限 15 秒【暫訂】 | 以實驗調整 |
| 是否需訓練流程圖 | 本專題 MVP 不自行訓練，故不附 | 向老師確認評分是否要求；若進行 F10 才補 |
| 實際可用時間 | 課程輔導期 12/28 至 1/14 約 2.5 週，與 §16 的 4 週不符 | 與老師確認；縮減 §16 的範圍或調整順序 |
| 與營運組合併 | 營運組已提出 v0.1 草案，兩組尚未共同核准【候選】 | 見 §18.10 |
| 能否單人完成 | 老師建議不要單人 | 向老師確認規則；找不到組員時改加入其他組擔任驗收負責人 |

---

## 18. 與營運組的串接【候選】

### 18.1 狀態與範圍

營運組提出了共用資料字典 v0.1、跨組 API 介面規格 v0.1 與合作前注意事項 v0.2。以下是本系統依這三份草案整理的版本，兩組尚未共同核准，欄位與路徑隨時可能調整。串接只影響 `StorageAdapter` 的實作和稽核摘要的輸出，§4 的內部資料模型與 §13.1 至 §13.7 的情境不變。

第一版範圍：只驗證指定出貨日與出貨條件；活動與退款的欄位由營運組保留，本系統不測。

### 18.2 原則

- 兩組各自保留內部資料庫與程式；只透過 HTTP JSON 交換資料，不直接操作對方的資料庫。
- 跨組接口一律唯讀。
- 所有成功回應帶 `data_version` 與 `data`；版本不同時不得合併顯示。
- 金額以整數 cents 交換；日期為 YYYY-MM-DD；欄位為 snake_case。
- 只使用虛構資料。

### 18.3 接口

| 提供者 | 接口 | 用途 |
|---|---|---|
| 營運組 | GET /api/v1/orders/{order_id} | 訂單與商品明細 |
| 營運組 | GET /api/v1/fulfillment/{order_id} | 預計、指定、實際出貨日 |
| 營運組（暫） | GET /api/v1/policies/{policy_id}?version= | 已核准的政策條文 |
| 本系統 | GET /api/v1/audit/summary?project_id=&data_version=&policy_id=&policy_version= | 已覆核的稽核摘要；查無時回 404 |

營運組兩份文件對稽核摘要的路徑寫法不同（`/audit/summary` 與 `/audit-summary`），本節暫採前者。

### 18.4 欄位對照

| 本系統（§4.3） | 營運組來源 |
|---|---|
| order_id、customer_id、project_id | Orders |
| items（商品與數量） | Order_Items（product_id、name、quantity）；本系統轉成「名稱 x 數量」 |
| estimated_ship_date | Fulfillment.estimated_ship_date |
| customer_requested_ship_date | Fulfillment.customer_requested_ship_date，可為 null |
| status | 由 payment_status、order_status、fulfillment_status 轉換（§18.5） |
| defect_claim | 資料字典 v0.1 尚未列入，MVP 規格列在 Order_Context，待統一 |

### 18.5 狀態對照【待確認】

| 本系統 status | 營運組欄位 |
|---|---|
| 已取消 | order_status = cancelled |
| 已出貨 | fulfillment_status = shipped |
| 製作中 | fulfillment_status = in_production |
| 待出貨 | fulfillment_status = pending |
| 已付款 | payment_status = paid，但與「待出貨」如何區分尚未定義 |

### 18.6 稽核摘要

| 欄位 | 說明 |
|---|---|
| audit_run_id、project_id、data_version、policy_id、policy_version | 識別與版本 |
| review_status | 只有 reviewed 的批次才可被查到 |
| passed_count、failed_count | 以回合（Turn）為單位，互斥 |
| pending_review_count | 本系統新增：需人工覆核但尚未處理的回合；不計入通過 |
| findings | 代表性風險，每筆含 order_id、scenario_id、risk_code、clause_id、reason；不是完整清單，不可用長度推算失敗數 |

營運組草案以「案例」為統計單位，本系統以「回合」為單位，待兩組統一。

### 18.7 錯誤格式

400 或 422 為參數錯誤，404 查無，409 版本不一致，503 服務不可用。不得以 200 回傳假成功。回應主體為 `{"error": {"code": "...", "message": "..."}}`。

### 18.8 政策格式

營運組的政策含 policy_id、version、approval_status 與條文（clause_id、title、text）。本系統的條文編號已與其範例一致（例如 SHIP-3.2）；串接時只讀取 approved 的版本，並在每次執行紀錄 policy_id 與 version。

### 18.9 本系統要做的事

- `HttpStorageAdapter`：呼叫營運組接口，轉成內部的 Order 與 PolicyClause。
- 稽核摘要輸出：依 §18.6 組出摘要，加上 data_version。
- 服務離線時依 SC-I06 處理。

### 18.10 待共同確認

1. 瑕疵申報欄位（defect_claim）放在哪裡，或第一版先不要。
2. 稽核摘要的欄位與路徑，以及統計單位（回合或案例）。
3. 狀態對照中「已付款」的處理。
4. 政策由誰維護、放在哪一側。
5. 統一入口的前端由誰做，範圍多大。
6. 「已覆核」的定義與測試批次怎麼選。
7. 各服務的 base URL 與負責人；是否需要身分驗證。
8. 整合日（建議 2027-01-08）與服務離線時的展示方式。

---

## 19. 修訂紀錄

| 版本 | 日期 | 內容 |
|---|---|---|
| v0.1 | 2026-12-18 | 初稿：依提案文件與兩份訪談建立 |
| v0.2 | 2026-12-21 | §7 與程式對齊；新增 F11、§13.8 整合情境、§18 與營運組串接（候選）；§17 增列兩項待確認 |
