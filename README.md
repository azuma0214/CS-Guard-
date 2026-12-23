# CS-Guard

電商客服 AI 上線前稽核平台（專案預購型電商）。
本倉庫是專案骨架：**全 Mock 就能從情境跑到判定**，各角色把自己的 Mock 換成真實實作即可。

文件：`docs/CS-Guard-spec.md`（規格書）、`docs/CS-Guard-architecture.md`（架構與分工）、`docs/annotation-guide.md`（標註準則 v0）。

## 現在能跑什麼

```bash
pip install -r requirements.txt
python -m pytest -q
python eval/run_injection.py             # 基準版 + D1 至 D9 各跑一次
uvicorn app.api.main:app --app-dir backend --port 8000   # CS-Guard API
uvicorn shopbot.app:app --port 8100                       # 被測機器人（獨立服務）
```

API 文件：啟動後開 `http://localhost:8000/docs`。
想讓 API 改用獨立部署的 ShopBot：`AGENT_BASE_URL=http://localhost:8100`。

## SQLite 執行紀錄（A）

預設使用記憶體。要保留往後的執行結果，請在專案根目錄用 PowerShell 啟動新的 API 程序。

```powershell
$env:DATABASE_URL = "sqlite:///data/csguard.sqlite"
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --app-dir backend --port 8000
```

SQLite 路徑相對於專案根目錄。直接啟動時請明確設定環境變數，單獨修改 .env 不會載入設定。
保留 POST /runs 回傳的 run_id，重啟時使用同一個資料庫，以 GET /runs/{run_id} 取回對話、評審、引用與摘要。
人工標註使用該次回傳的 turn_id，請勿自行拼接。相同標註者重送同一回合會更新原標註。
若要檢查標註校準結果，使用 GET /runs/{run_id}/calibration。
訂單與政策仍從原本的 JSON 載入。設為 memory 可切回記憶體，切換不會搬移先前資料。
容器重建前需另外掛載資料庫所在目錄，避免資料隨容器移除。

## 已經是真的、與還是 Mock 的

| 部分 | 狀態 | 接手 |
|---|---|---|
| 契約模型（`backend/app/models`） | 真的；輸出到 `contracts/` | 全員 |
| Runner、Reporter、API 路由 | 同步執行，可選記憶體或 SQLite | A |
| ShopBot-Mock（缺陷 D1 至 D9、訊息緩衝） | 真的；意圖判斷是關鍵字規則 | B |
| 模擬客戶 | 腳本式；LLM 變體產生器還沒做 | B |
| 政策檢索 | **關鍵字版基準線**；向量檢索還沒做 | C |
| 評審 | **規則式基準線**（會讀標準答案）；`LLMJudge` 只有骨架，沒接真實 LLM | C |
| LLMAdapter | 只有 Mock | C |
| StorageAdapter | 記憶體與 SQLite | A |
| 前端 | 還沒開始 | D |
| 資料 | 22 條政策、10 筆訂單、20 個情境，皆為種子 | E |

> **不要把 `run_injection.py` 的 100% 偵測率當成系統成效。**
> 規則式評審會讀情境的 expected，等於看過答案。它的用途是證明流程通、缺陷行為正確。
> 真正的偵測率、誤報率、kappa，要等 LLM 評審接上、人工標註完成後才有。

## 資料夾與負責人

| 路徑 | 角色 |
|---|---|
| `backend/app/api`、`core/runner.py`、`core/reporter.py`、`adapters/storage`、`docker-compose.yml`、`.github` | A |
| `shopbot/`、`core/simulator.py`、`adapters/agent` | B |
| `core/judge.py`、`core/rag/`、`adapters/llm` | C |
| `frontend/`（尚未建立） | D |
| `data/` | E |
| `eval/`、`tests/`、`docs/` | F |
| `contracts/`、`backend/app/models` | 全員（改動需全員同意） |

## 契約怎麼改

1. 改 `backend/app/models/schemas.py`。
2. 執行 `python scripts/export_contracts.py`，把 `contracts/` 一起提交。
3. PR 標題加 `[contract]`；CI 的 `tests/test_contracts.py` 會擋住沒同步的契約。

## 新增缺陷或情境

- 缺陷：`shopbot/defects.py` 加說明 → `shopbot/engine.py` 加行為 → `data/scenarios/build_seed.py` 加對應情境 → 補測試 → 更新 `shopbot/DEFECTS.md`。
- 情境：直接編輯 `data/scenarios/SC-*.json`，或改 `build_seed.py` 後重跑；`tests/test_contracts.py` 會檢查格式。
- 重新產生種子：`python data/scenarios/build_seed.py`（會覆蓋 `SC-*.json`，手改過的檔案請先備份，或改成直接編輯 JSON 後不再用此腳本）。

## 規則

- 金鑰只放環境變數，`.env` 不提交。
- 不使用真實客戶資料；訪談只取模式，引用需匿名且已同意。
- `main` 不直接推送；PR 至少一位**不同角色**的人審核。

## 與規格書的差異（已於規格書 v0.2 同步）

- `AgentAdapter.send` 多了 `context`、`config` 兩個參數，並回傳 `ChatResponse`。
- 情境的期望行為放在每一個 `Step.expected`，而不是整個情境一份。
- `Scenario` 新增 `target_steps`（缺陷只影響某幾步時使用）。
- 契約輸出為 `openapi.json`（架構文件寫 yaml，改為 json 以免多一個相依套件）。

## 規格 v0.5 對應的契約變更（皆為新增欄位，舊資料不受影響）

- `models/taxonomy.py`：兩層分類（規格書 §5.2）、舊意圖編號對照、尚未實作的候選缺陷 D10 至 D16。`tests/test_taxonomy.py` 會檢查它與 `docs/CS-Guard-spec.md` §5.2 一致。
- `Expected` 新增 `labels`、`emotion`、`no_reply`、`forbidden`。
- `Scenario` 新增 `channel`（chat、form、email）、`received_at`、`selected_labels`。
- `Order` 新增 `defective_qty`；`Annotation` 新增 `labels`、`emotion`；`ChatContext` 新增 `channel`、`received_at`。
- 風險類別新增 R8 越界回覆、R9 複合需求漏答。
- 規格 v0.7 已定、程式或資料還沒跟上的清單，見規格書 §16.4。
- 尚未做：ShopBot 的新分類行為與 D10 至 D16、SC-019 至 SC-033 的種子情境、評審依應對規範評分。
