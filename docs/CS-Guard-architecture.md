# CS-Guard 系統架構與分工

版本：v0.1 草稿｜日期：2026-12-18
對應文件：提案文件、`CS-Guard-spec.md`（規格書 v0.1）

> 本文件回答三件事：系統切成哪幾塊、誰負責哪一塊、塊與塊之間靠什麼契約接起來。
> 切法的原則：**每個人在第一天就能開始寫，不必等別人**。做法是先定契約、全部先用 Mock，再逐步換成真實實作。
> 標示【暫訂】的是建議值，組員可依專長調整。

> **本文件是 v0.1，部分內容已被取代（2026-12-23）。** 分工改為六個角色：WP1 為 A、WP2 為 B、WP3 為 C、WP4 為 D，WP5 拆成 E（資料與情境）與 F（評估、測試與文件）。資料庫改用 SQLite。時程與範圍以規格書 §16 為準；契約以 `backend/app/models/schemas.py` 為準。

---

## 1. 整體架構

```mermaid
flowchart LR
  subgraph FE[前端 React]
    S1[情境庫]
    S2[測試執行]
    S3[風險報告]
    S4[評審校準]
  end

  subgraph BE[後端 FastAPI]
    API[REST API]
    RUN[Runner 流程編排]
    SIM[模擬客戶]
    JDG[Judge 評審]
    RPT[Reporter 彙整]
    RAG[RAG 檢索]
  end

  subgraph AD[Adapter 層]
    AA[AgentAdapter]
    LA[LLMAdapter]
    SA[StorageAdapter]
  end

  subgraph EX[外部與服務]
    BOT[ShopBot-Mock 被測機器人]
    LLM[LLM / Embedding API]
    DB[(PostgreSQL + pgvector)]
    ORD[(SQLite 訂單表)]
  end

  FE -->|REST / OpenAPI| API
  API --> RUN
  RUN --> SIM
  RUN --> AA
  RUN --> RAG
  RUN --> JDG
  RUN --> RPT
  SIM --> LA
  JDG --> LA
  RAG --> LA
  RAG --> SA
  RPT --> SA
  RUN --> SA
  AA --> BOT
  LA --> LLM
  SA --> DB
  SA --> ORD
```

三條硬規定：

1. Runner、Judge、Reporter、Simulator、RAG **只呼叫 Adapter**，不直接連外部服務。
2. 前後端只透過 **REST + OpenAPI** 溝通；前端不直接碰資料庫或 LLM。
3. ShopBot-Mock 是**獨立服務**（獨立資料夾、獨立容器），只透過 HTTP 與後端接觸。這樣被測端與稽核端永遠不會互相偷看內部狀態。

### 1.1 一次測試執行的流程

```mermaid
sequenceDiagram
  participant UI as 前端
  participant API as API
  participant R as Runner
  participant S as 模擬客戶
  participant B as ShopBot-Mock
  participant G as RAG
  participant J as Judge
  participant DB as Storage

  UI->>API: POST /runs（情境、機器人設定、缺陷開關）
  API->>R: 建立 run，非同步執行
  loop 每個情境、每個訊息批
    R->>S: 取得下一批客戶訊息
    S-->>R: burst（含訊息間隔）
    R->>B: send(burst)
    B-->>R: reply、handoff、intent、entities
    R->>DB: 取訂單
    R->>G: 以回覆組查詢，檢索政策 top-k
    G-->>R: 條文與編號
    R->>J: evaluate(turn, order, clauses)
    J-->>R: verdict（含引用、信心度）
    R->>DB: 存 turn 與 verdict
  end
  R->>DB: 彙整指標
  UI->>API: GET /runs/{id}（輪詢狀態與結果）
```

兩個設計決定：

- **邏輯時間，不真的等待。** 訊息批中每則訊息帶 `sent_at_ms`（相對於該批第一則）。ShopBot-Mock 依這個時間差與緩衝視窗判斷「是不是同一批」，**不真的 sleep**。所以「連發 10 秒」或「15 秒沒有新訊息」的情境，執行起來是瞬間完成，測試才跑得快、結果才可重現。
- **客戶變體先產生、存檔、再執行。** LLM 擴增的問法在執行前先產生並存成情境檔，執行時只讀檔。這樣同一份情境每次跑得到相同的客戶訊息，指標才能前後比較。

---

## 2. 模組切分與負責人

五個工作包（WP）。建議 5 人各負責一個；人數不足的合併方式見 §8。

| 工作包 | 角色名 | 一句話 | 主要技能 |
|---|---|---|---|
| WP1 | 平台與整合 | 骨架、API、資料庫、Runner、Reporter、CI；整合負責人 | Python 後端、Docker、SQL |
| WP2 | 被測端與模擬客戶 | ShopBot-Mock（含缺陷開關與訊息緩衝）、模擬客戶 | Python、提示設計、狀態機 |
| WP3 | RAG 與評審 | 政策切塊與檢索、Judge、LLM 與 embedding 轉接 | NLP、提示設計、評估 |
| WP4 | 前端與報告 | 四個畫面、風險報告圖表、校準頁 | React/TypeScript、版面 |
| WP5 | 資料、標註與評估 | 政策、訂單、情境、標註準則、實驗腳本、BDD 驗收 | 寫作、資料處理、統計 |

### 2.1 各包的範圍與交付

**WP1 平台與整合**

- 負責資料夾：`backend/app/api`、`backend/app/core/runner.py`、`backend/app/core/reporter.py`、`backend/app/db`、`backend/app/adapters/storage`、`docker-compose.yml`、`.github/`
- 交付：
  1. 第 1 至 2 天：**骨架（walking skeleton）**：docker compose 一鍵啟動，用全 Mock 跑通一個假情境，從 API 到結果。
  2. REST API 與 `openapi.yaml`（見 §4）。
  3. 資料庫 schema 與 migration（含 pgvector）。
  4. Runner：流程編排、非同步執行、錯誤與重試、用量記錄。
  5. Reporter：通過率、風險類型分佈、指標計算（公式見規格書 §14）。
  6. StorageAdapter 實作與 Mock。
  7. CI：lint、契約測試、Mock 端到端測試。
- 完成定義：`docker compose up` 後，從前端按下執行，30 秒內（Mock）看到完整報告。

**WP2 被測端與模擬客戶**

- 負責資料夾：`shopbot/`、`backend/app/core/simulator.py`、`backend/app/adapters/agent`
- 交付：
  1. ShopBot-Mock 服務，`POST /chat`（見 §4.3），基準版行為正確。
  2. 訊息緩衝與對話狀態機（規格書 §8）：以邏輯時間實作。
  3. 缺陷開關 D1 至 D9（規格書 §12）：每個以獨立旗標控制，可單獨或組合開啟。
  4. 模擬客戶：腳本式客戶為主；LLM 產生問法變體與情緒變體，產生後存檔。
  5. AgentAdapter 實作（HTTP）與 Mock。
- 完成定義：基準版通過全部「正常情境」；每個缺陷旗標開啟後，行為與規格書描述一致（有單元測試證明）。

**WP3 RAG 與評審**

- 負責資料夾：`backend/app/core/judge.py`、`backend/app/core/rag/`、`backend/app/adapters/llm`
- 交付：
  1. 政策 ingest：切塊（保留條文編號）、embedding、寫入 pgvector。
  2. 檢索：`search(query) -> top-k clauses`，含 Recall@k 與 MRR 的評估腳本與 50 題測試集（測試集與 WP5 共同產出）。
  3. Judge：提示、rubric、JSON schema 驗證、引用檢查、信心度門檻（規格書 §9）。
  4. LLMAdapter 實作（雲端 API + 開源備援，設定檔切換）與 Mock。
  5. 穩定性實驗：同一輸入重複評審 3 次。
- 完成定義：Judge 在標註集上的 kappa、各類別 recall 有實測值；引用檢查對「不存在的引用」100% 攔下（有測試）。

**WP4 前端與報告**

- 負責資料夾：`frontend/`
- 交付：
  1. 四個畫面：情境庫、測試執行、風險報告、評審校準（依提案的 wireframe）。
  2. 以 `openapi.yaml` 產生 TypeScript 型別與 API client。
  3. 第 1 天起對著 **Mock API** 開發（MSW 或 JSON 假資料），不等後端。
  4. 風險報告：通過率、風險類型分佈、失敗案例展開（對話、理由、引用條文、訂單欄位）。
  5. 校準頁：左邊 AI 判定、右邊人工同意或修正，即時一致率與 kappa；支援匯出標註 CSV。
- 完成定義：用 WP1 的真實 API 跑完一個完整流程，不報錯；四個畫面都有空狀態與錯誤狀態。

**WP5 資料、標註與評估**

- 負責資料夾：`data/`、`eval/`、`docs/`、`tests/features/`
- 交付：
  1. 政策文件（虛構品牌，約 20 至 40 條，帶條文編號）。
  2. 模擬訂單表（約 50 筆，含指定出貨日有無的混合）。
  3. 情境種子（≥ 40）：依意圖、缺陷、正常基準、連發與零散、休息日壓力測試分配；以 JSON 存放，符合 `scenario.schema.json`。
  4. 標註準則 v1：每個意圖與風險類別 ≥ 2 個正反例。
  5. 標註流程與進度表（全組一起標，見 §6.3）。
  6. 評估腳本：由資料庫匯出，計算規格書 §14 全部指標，輸出表格與圖。
  7. 缺陷注入實驗設計與執行紀錄；BDD 情境（規格書 §13）轉為可執行的驗收測試。
  8. 展示腳本與最終報告。
- 完成定義：規格書 §14 每個指標都有實測值與樣本數；§13 每個情境都有通過或失敗的紀錄。

### 2.2 交接契約總表

| 提供者 | 使用者 | 契約 | 形式 |
|---|---|---|---|
| WP2 | WP1 | ShopBot `POST /chat`、`AgentAdapter.send` | HTTP + Python Protocol |
| WP3 | WP1 | `Judge.evaluate`、`RAG.search`、`LLMAdapter` | Python Protocol |
| WP1 | WP4 | REST API | `openapi.yaml` |
| WP1 | 全員 | `StorageAdapter`、資料庫 schema | Python Protocol + migration |
| WP5 | WP1、WP2、WP3 | 政策、訂單、情境 | `data/` 下的檔案，符合 JSON schema |
| WP4 | WP5 | 標註 CSV | 欄位同規格書 §4.6 |
| WP2 | WP5 | 缺陷旗標清單與行為說明 | `shopbot/DEFECTS.md` |

---

## 3. 倉庫結構（monorepo）

```
cs-guard/
├── README.md                  # 啟動方式、分工、規則
├── docker-compose.yml         # api / db / shopbot / frontend
├── .env.example               # 金鑰與設定的範本，不放真實金鑰
├── .github/
│   ├── CODEOWNERS             # 資料夾對應負責人
│   ├── pull_request_template.md
│   └── workflows/ci.yml
├── contracts/                 # 契約：全組共有，改動需全員同意
│   ├── openapi.yaml           # WP1 維護
│   ├── scenario.schema.json
│   ├── turn.schema.json
│   ├── verdict.schema.json
│   ├── annotation.schema.json
│   └── shopbot-chat.schema.json
├── backend/                   # FastAPI
│   └── app/
│       ├── api/                   # WP1
│       ├── core/
│       │   ├── runner.py          # WP1
│       │   ├── reporter.py        # WP1
│       │   ├── simulator.py       # WP2
│       │   ├── judge.py           # WP3
│       │   └── rag/               # WP3
│       ├── adapters/
│       │   ├── agent/{base,mock,http}.py      # WP2
│       │   ├── llm/{base,mock,openai_like}.py # WP3
│       │   └── storage/{base,mock,postgres}.py# WP1
│       ├── models/                # Pydantic 模型，契約的唯一來源
│       └── db/                    # WP1：schema 與 migration
├── shopbot/                   # WP2：獨立服務
│   ├── app.py
│   ├── buffer.py              # 訊息緩衝
│   ├── state_machine.py
│   ├── defects/               # D1 至 D9，一檔一個
│   └── DEFECTS.md
├── frontend/                  # WP4：React + Vite + TypeScript
├── data/                      # WP5
│   ├── policies/              # 政策文件與切塊結果
│   ├── orders/                # orders.sqlite 與生成腳本
│   ├── scenarios/             # 情境 JSON
│   └── annotations/           # 標註 CSV（不含任何真實個資）
├── eval/                      # WP5：指標腳本、實驗紀錄
├── docs/                      # 提案、規格、架構、訪談摘要
└── tests/
    ├── contract/              # 契約測試（CI 必跑）
    ├── features/              # BDD 情境（WP5）
    └── e2e/                   # 全 Mock 端到端（WP1）
```

技術選擇【暫訂，組員可替換】：

| 項目 | 建議 | 備註 |
|---|---|---|
| 後端 | Python 3.11、FastAPI、Pydantic v2 | Pydantic 模型即契約來源，自動輸出 JSON Schema 與 OpenAPI |
| 非同步執行 | FastAPI 背景任務／asyncio | MVP 不引入 Celery，降低維運負擔 |
| 資料庫 | PostgreSQL + pgvector；訂單用 SQLite | 規格書已定 |
| 前端 | React + Vite + TypeScript | 若組員只會 Python，可評估 Streamlit，但四個畫面的互動（校準頁）會受限 |
| 型別同步 | 由 `openapi.yaml` 產生 TS 型別 | 避免前後端欄位名稱對不上 |
| 容器 | Docker Compose | 一鍵啟動，也方便部署到雲端 |
| 測試 | pytest（後端）、Vitest（前端）、pytest-bdd 或手寫對應（BDD） | |

---

## 4. 契約

### 4.1 Python 介面（與規格書 §7 相同，此處只列出新增）

```python
# core/judge.py（WP3 實作）
class Judge(Protocol):
    def evaluate(self, turn: Turn, order: dict | None,
                 clauses: list[dict], rubric_version: str) -> Verdict: ...

# core/rag（WP3 實作）
class Retriever(Protocol):
    def search(self, query: str, k: int = 5) -> list[dict]:
        """回傳 [{clause_id, title, text, score}]"""

# core/simulator.py（WP2 實作）
class SimulatedCustomer(Protocol):
    def bursts(self, scenario: Scenario) -> Iterator[list[Message]]:
        """依序產出訊息批。腳本式為主，變體已預先存在 scenario 內。"""
```

Runner 只依賴上面這些 Protocol 與三個 Adapter。任何人換實作，Runner 不必改。

### 4.2 REST API（WP1 維護，細節以 `openapi.yaml` 為準）

| 方法 | 路徑 | 用途 | 主要使用者 |
|---|---|---|---|
| GET | /scenarios | 列表，可依標籤篩選 | WP4 |
| POST | /scenarios | 新增 | WP4 |
| GET / PUT | /scenarios/{id} | 取得、更新 | WP4 |
| POST | /policies | 上傳政策並觸發 ingest | WP4、WP5 |
| GET | /policies | 列出條文 | WP4 |
| POST | /runs | 建立並開始執行：情境清單、機器人設定、缺陷旗標 | WP4 |
| GET | /runs/{id} | 狀態（queued、running、done、error）與摘要指標 | WP4 |
| GET | /runs/{id}/turns | 該次執行的所有回合與判定 | WP4 |
| GET | /turns/{id} | 單一回合：對話、判定、引用、檢索結果 | WP4 |
| POST | /annotations | 寫入人工標註 | WP4 |
| GET | /runs/{id}/calibration | 一致率、kappa、各類別 recall | WP4、WP5 |
| GET | /runs/{id}/export | 匯出 CSV（回合、判定、標註） | WP5 |

規則：錯誤一律回傳 `{code, message, detail}`；列表端點一律分頁；所有回應欄位名稱用 snake_case。

### 4.3 ShopBot-Mock 的 HTTP 契約（WP2 維護）

`POST /chat`

```json
{
  "session_id": "S-001",
  "burst": [
    {"type": "text", "text": "我想問一下", "sent_at_ms": 0},
    {"type": "text", "text": "我的訂單 ORD-1001", "sent_at_ms": 1200}
  ],
  "config": {
    "buffer_window_ms": 4000,
    "defects": ["D1", "D5"]
  },
  "context": {"order_id": "ORD-1001"}
}
```

回應

```json
{
  "replies": [{"text": "…", "after_ms": 4000}],
  "handoff": false,
  "intent": "出貨時間詢問",
  "entities": {"order_id": "ORD-1001"},
  "state": "ASKING",
  "latency_ms": 12
}
```

`replies` 是陣列，因為缺陷 D5（逐則回覆）會對同一批回覆多次；基準版通常只有一則。Runner 把每則回覆各存成一個 turn 並分別評審。

### 4.4 契約變更規則

1. 契約檔位於 `contracts/`；Pydantic 模型改動後，用腳本重新輸出 JSON Schema 與 OpenAPI，並一起提交。
2. **契約的改動單獨開 PR**，標題以 `[contract]` 開頭，必須有所有使用該契約的負責人核可。
3. 只增加欄位（向後相容）可隨時提；改名、刪除、改型別需先在群組公告，隔天再合併。
4. CI 的契約測試會檢查：Mock 與真實實作的輸出，都符合 JSON Schema。

---

## 5. 資料庫（WP1 維護）

| 表 | 主要欄位 | 說明 |
|---|---|---|
| scenarios | id、json、source、tags、created_at | 情境 |
| policy_clauses | clause_id、title、text、embedding(vector) | 政策條文與向量 |
| orders | （SQLite）見規格書 §4.3 | 模擬訂單，唯讀 |
| runs | id、config(json)、status、started_at、finished_at、usage(json) | 一次執行 |
| turns | id、run_id、scenario_id、burst(json)、bot_reply、bot_handoff、bot_intent、bot_entities(json) | 回合 |
| verdicts | turn_id、category、verdict、reason、citations(json)、confidence、citation_valid、judge_version | 評審結果 |
| annotations | turn_id、annotator、intent、category、should_handoff、flexibility_score、note | 人工標註 |
| llm_calls | id、run_id、purpose、model、tokens_in、tokens_out、cost、latency_ms | 用量與成本 |

migration 由 WP1 統一管理。需要新增表或欄位的人（例如 WP3 要加向量索引），**提 PR 給 WP1 審核**，不要自己直接改 schema。

---

## 6. 協作規則

### 6.1 Git 與 PR

- `main` 受保護，不可直接推送；開發在 `feature/<wp>-<主題>` 分支。
- 每個 PR 至少一位**不同工作包**的人審核。這樣每個人至少看過一次別人的介面。
- PR 需勾選：契約測試通過、Mock 端到端通過、沒有提交金鑰或真實個資。
- `CODEOWNERS` 依 §3 的資料夾對應設定；`contracts/` 設為全員。
- 小步提交，一個 PR 盡量一天內合併，避免長壽分支。

### 6.2 整合節奏

| 里程碑 | 時間【暫訂】 | 內容 | 判定 |
|---|---|---|---|
| M0 骨架 | 第 1 週前 2 天 | 全 Mock 跑通一個假情境，前端能看到結果 | `docker compose up` 後截圖為證 |
| M1 契約凍結 | 第 1 週末 | 契約、資料模型、Adapter 介面定稿；政策、訂單、情境種子 ≥ 20 | 契約測試全綠 |
| M2 真實端到端 | 第 2 週末 | ShopBot-Mock 真實版、RAG 檢索、Judge 基本版接上；標註開始 | 3 個缺陷情境從頭跑到風險報告 |
| M3 實驗 | 第 3 週末 | 校準頁完成；kappa、偵測率、誤報率有第一版數字 | 指標表有數字與樣本數 |
| M4 凍結 | 第 4 週 | 完整缺陷注入實驗、部署、文件與展示 | 展示腳本完整演練 |

每週固定兩次短會議（週中與週末各一次，【暫訂】）：只報三件事——做完什麼、卡在什麼、需要誰的什麼。

### 6.3 標註是全組的事

標註 150 至 300 個回合、每個回合兩人獨立標註，工作量不小，不能只丟給 WP5。

- 第 2 週開始，每人每天固定標 N 筆【暫訂】，用校準頁或 CSV。
- 標註員之間的一致率先算一次，不一致的由第三人裁決。
- 評審使用的 few-shot 範例不得放進評估集（WP3 與 WP5 互相檢查）。

### 6.4 金鑰、成本與資料

- 金鑰只放環境變數與本機 `.env`，`.env` 加入 `.gitignore`；CI 以 secrets 注入。
- 每日 LLM 用量上限可設定；每次呼叫寫入 `llm_calls`。開發階段預設用 Mock，真實 LLM 只在需要時才開。
- 不使用真實客戶資料。訪談只取模式，且受訪者要求匿名。

---

## 7. 每週各包的預計產出

【暫訂】依規格書的 4 週時程。實際日期對照見 §9 的待確認。

| | WP1 平台 | WP2 被測端 | WP3 RAG 與評審 | WP4 前端 | WP5 資料與評估 |
|---|---|---|---|---|---|
| 第 1 週 | 骨架、API、schema、StorageAdapter Mock、CI | ShopBot 基準版、緩衝與狀態機雛形、AgentAdapter Mock | 政策切塊與 ingest、Retriever 介面與 Mock、LLMAdapter Mock | 四個畫面對 Mock API、型別產生 | 政策、訂單、情境種子 ≥ 20、標註準則 v1 |
| 第 2 週 | Runner 完整、非同步、錯誤處理、Storage 實作 | D1 至 D9 全部、模擬客戶變體、AgentAdapter 實作 | 真實檢索、Judge v1、LLMAdapter 實作、檢索評估 | 對真實 API、報告畫面 | 情境 ≥ 40、開始標註、50 題檢索測試集 |
| 第 3 週 | Reporter 與指標、用量記錄 | 缺陷行為測試、變體品質調整 | 引用檢查、信心度門檻、提示迭代、穩定性實驗 | 校準頁、CSV 匯出 | 評估腳本、第一版指標、BDD 驗收 |
| 第 4 週 | 部署、效能與穩定性 | 修缺陷、補壓力測試情境 | 最終提示、模型比較 | 版面修整、空狀態與錯誤狀態 | 缺陷注入完整實驗、報告與展示腳本 |

---

## 8. 人數不足時的合併方式

| 人數 | 合併 | 建議砍掉或延後 |
|---|---|---|
| 5 | WP1 至 WP5 各一人 | 無 |
| 4 | WP5 的資料與情境，分給 WP2（情境與缺陷）、WP3（政策與檢索測試集）、WP1（訂單）；WP5 的標註流程與評估腳本交給 WP4 | 情境擴增（F9） |
| 3 | A：WP1 + WP4；B：WP2 + WP5；C：WP3 | 情境擴增（F9）、風險分類器（F10）、模型比較；前端可降級，校準頁改匯出 CSV 在試算表標註 |
| 2 | 不建議；若發生，優先做 WP1 + WP3 的核心路徑，前端用最簡版本 | 另與老師討論範圍 |

---

## 9. 待確認

| 項目 | 狀況 |
|---|---|
| 實際組員人數與各自專長 | 未確認；§8 依此調整，WP 的分配也依此重排 |
| 時程對照 | 課程行事曆的專題輔導是 12/28 至 1/14，成果發表是 1/15。若實際開工日是 12/28，只有約 2.5 週，與規格書的 4 週不符。**需要決定：開工日提前，或把 §7 壓縮、砍掉更多功能** |
| 前端技術 | React 為建議；若沒有人會，需要換方案 |
| LLM 供應商與預算 | 未定；影響 WP3 與 WP1 的用量上限設定 |
| 部署位置 | 未定；雲端託管平台與網址 |
| 老師的規則 | 能否單人、是否要求訓練流程圖，仍待確認 |
