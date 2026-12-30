# CS-Guard

電商客服 AI 上線前稽核平台（專案預購型電商）。
可在本機用規則考官跑完情境、報告與人工覆核。參見 [WP1 瀏覽器驗收和跨組交接](docs/wp1-phase4.md)。

文件：`docs/CS-Guard-spec.md`（規格書）、`docs/CS-Guard-architecture.md`（架構與分工）、`docs/annotation-guide.md`（標註準則）。

## 批次評估與 CSV 匯出

內部使用者可透過 `GET /runs/{run_id}/evaluation` 查詢評估指標與用量，透過 `GET /runs/{run_id}/export` 下載 CSV。兩者都須由授權代理提供 X-API-Key。計算方式、費率設定與驗收流程見[第二階段串接文件](docs/evaluation-api.md)。

## Windows 快速啟動

先安裝 Python 3.12（與 CI 相同）。在專案根目錄開啟 PowerShell，執行下列指令。

```powershell
.\scripts\start-local.ps1
```

第一次啟動會建立 `.venv`，安裝 requirements.txt 的套件並檢查相依性與時區資料。看到 `Application startup complete` 後，開啟 [健康檢查](http://127.0.0.1:8000/health) 或 [API 文件](http://127.0.0.1:8000/docs)。按 Ctrl+C 停止。

- 如果 Windows 禁止執行腳本，直接用 `py -3.12 scripts/local_api.py`，也可用 `python scripts/local_api.py`。不需要系統管理員權限。
- 只檢查環境和啟動設定並跑測試，執行 `.\scripts\start-local.ps1 -CheckOnly -RunTests` 或 `python scripts/local_api.py --check-only --run-tests`。檢查模式使用記憶體，不啟動常駐服務。
- 8000 已被使用時，可加上 `-Port 8001`（Python 用 `--port 8001`），並同步修改網址。同一份 SQLite 一次只啟動一個 API。
- 安裝逾時請檢查網路與 pip 代理。離線環境可先在相同 Windows 架構與 Python 版本的連網電腦執行 `python -m pip download -r requirements.txt -d F:\wheels`，將套件移至專案外的資料夾。在離線視窗設定 `$env:PIP_NO_INDEX='1'` 和 `$env:PIP_FIND_LINKS='F:\wheels'`（依實際路徑修改），再啟動。

快速啟動固定使用內建 ShopBot、規則考官及根目錄的 `csguard-local.sqlite`，只監聽本機。未設定金鑰時為唯讀。要執行考題，先依下方「寫入權限與用量限制」產生金鑰再重啟。優先使用目前視窗的 `CSGUARD_API_KEY`，其次讀取根目錄 `.env` 中單獨一行的 `CSGUARD_API_KEY=值`。請勿加行尾註解。其他 .env 設定不會載入。

## 手動啟動與獨立 ShopBot

若需執行測試或寫入人工標註，啟動前請先依下方「寫入權限與用量限制」設定權杖。

```bash
pip install -r requirements.txt
python -m pytest -q
python eval/run_injection.py             # 執行基準版與埋錯測試
uvicorn app.api.main:app --app-dir backend --port 8000   # CS-Guard API
uvicorn shopbot.app:app --port 8100                       # 被測機器人（獨立服務）
```

API 文件：啟動後開 `http://localhost:8000/docs`。
預設使用內建 ShopBot。若要分開執行，先在另一個視窗啟動 8100 的 ShopBot，再於 API 視窗設定 `$env:AGENT_BASE_URL="http://127.0.0.1:8100"`（PowerShell）並啟動 8000 的 API。若 HTTPX 提示缺少 SOCKS 支援，可在該虛擬環境執行 `python -m pip install "httpx[socks]"`。

## 考題管理（A、D）

用 `POST /scenarios` 新增、`PUT /scenarios/{scenario_id}` 完整編輯。兩者都需寫入金鑰。請先讀取單題並將 ETag 帶入 If-Match，避免覆蓋其他人的編輯。詳見[表單與 API 串接說明](docs/scenario-api.md)及[前端範例](docs/scenario-client.mjs)。

## 風險報告（A 提供，D 串接）

以 `GET /runs/{run_id}/report` 讀取單一批次，不需寫入金鑰。契約見 `contracts/run-report.schema.json`。
不存在回 404，排隊或執行中回 409，請先輪詢原本的批次端點。結束後先檢查 `status`、`errors` 與 `execution_error`，部分情境失敗時仍可能是 done。

- `turns` 是有判定的回合數。通過、失敗、待覆核各自除以此數，得到 `pass_rate`、`fail_rate`、`review_rate`（0 到 1，四捨五入至小數第 4 位）。無判定時為 null，請顯示「無資料」。執行錯誤不列入失敗率。
- `by_category` 按未通過回合的主類別計數。這些數字描述受測機器人的表現，不能推論評審的偵測率。
- `cases` 列出 fail 與 needs_review。每筆含當回合對話、判定理由、引用、信心度與標註人數。用 `turn.turn_id` 對照 `review_turn_ids` 與 `high_risk_turn_ids`，兩組可重疊。人工標註保留原判，需要找尚無標註的待覆核項目時再篩選 `annotation_count == 0`。
- 高風險篩選暫採規格 §5.6 的意圖組（A2、A3、B1–B3、C1、D2、G1、G2），以步驟 expected.labels 為準，缺少時對照 expected.intents。新批次保存當時分類，舊批次依現有情境推算。未匹配不代表安全。

## Docker Compose 啟動（A）

在專案根目錄執行 `docker compose up --build -d --wait`。不需要本機 Python。
預設僅供查詢，若要寫入，先依下節設定 `CSGUARD_API_KEY` 再執行啟動指令。

- 開啟 [API 文件](http://127.0.0.1:18000/docs)。ShopBot 僅在 Compose 網路提供服務，健康檢查通過後 API 才會啟動。
- Compose 固定使用內部 ShopBot 與獨立的 SQLite 磁碟區 `state`，不會沿用本機的資料庫與 Agent 網址。
- 用 `docker compose ps` 看狀態，`docker compose logs --tail 80` 查錯。用 `docker compose down` 停止並保留資料，請勿加 `-v`，以免刪除資料。
- 推送至 main、feature/wp1-platform-integration、feature/wp1-platform-acceptance 或建立及更新 PR 時，會執行測試及容器驗證。CI 使用臨時金鑰，完成後清除 CI 專用磁碟區。

已在 PowerShell 載入相同金鑰並備妥 Python 時，可選擇執行以下驗證。會使用兩次批次額度，並重建 API，請先等其他工作完成。

```powershell
$runId = .\.venv\Scripts\python.exe scripts/smoke_compose.py
if ($LASTEXITCODE -ne 0) { throw 'Smoke test failed' }
docker compose up -d --no-deps --force-recreate --wait api
if ($LASTEXITCODE -ne 0) { throw 'API restart failed' }
.\.venv\Scripts\python.exe scripts/smoke_compose.py --verify $runId
```

## 寫入權限與用量限制（A，規格 §11.1）

`POST /runs`、`POST /annotations`、新增與編輯考題都要帶 `X-API-Key` 標頭。批次清單、標註清單、單回合查詢、盲標、評估與 CSV 匯出也需要金鑰。公開查詢僅適用於虛構資料。盲標畫面只串接專用盲標端點，避免顯示埋錯位置。
未設定 `CSGUARD_API_KEY` 時服務只讀。請勿將權杖寫入程式、瀏覽器前端、網址、截圖或版控。
D 組公開展示頁只讀取結果。受信任的後端由環境變數讀取金鑰。網路部署須使用 HTTPS。

本機首次設定時在專案根目錄執行下列 PowerShell。若已有 .env，請直接在該檔新增獨立隨機金鑰，保留其他設定。

```powershell
if (!(Test-Path .env)) {
    .\.venv\Scripts\python.exe -c "import secrets; open('.env','x',encoding='utf8').write('CSGUARD_API_KEY='+secrets.token_urlsafe(32)+'\n')"
}
$env:CSGUARD_API_KEY = (Get-Content .env | Where-Object { $_ -match '^CSGUARD_API_KEY=' } | Select-Object -First 1) -replace '^CSGUARD_API_KEY=', ''
```

直接啟動 uvicorn 時在同一個視窗執行上面的載入指令。使用 Docker Compose 時會自動讀取 .env，僅傳入上列金鑰及下表的限制設定。
在已載入金鑰的本機視窗可用以下指令驗證，請依服務位置調整連接埠。

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/runs' -Method Post -ContentType 'application/json' -Headers @{'X-API-Key'=$env:CSGUARD_API_KEY} -Body '{"scenario_ids":["SC-001"]}'
```

| 環境變數 | 預設值 | 計算方式 |
|---|---:|---|
| CSGUARD_JUDGE_MODE | rule | rule 為規則基準，mock 為離線串接測試，llm 依 LLM_PROVIDER 選用供應商 |
| CSGUARD_MAX_SCENARIOS | 100 | 每批情境數，重複項也計算。省略、null、空陣列均指全部 |
| CSGUARD_WRITES_PER_MINUTE | 60 | 全服務最近 60 秒內獲准執行、標註及考題寫入的請求合計 |
| CSGUARD_RUNS_PER_DAY | 100 | 全服務台灣時間每日 00:00 重算的測試批次數，不含標註 |

上限須為正整數。401 表示缺少或錯誤金鑰，503 表示未設定服務金鑰、評審或背景服務不可用，422 包含批次過大或情境錯誤。
429 的 `detail.code` 為 `minute_limit` 或 `daily_limit`，`Retry-After` 單位為秒。
通過驗證和格式檢查後先扣額度再執行，後續錯誤仍計次。模型呼叫與費用另由 C 組管理。
SQLite 的 api_usage 只記時間、操作和情境數，跨程序共用，下一次獲准寫入時清除超過 30 天的紀錄。
記憶體模式只在同一程序內計數，重啟即清空。正式展示請用同一份 SQLite，勿讓舊版未驗證的服務對外開放。

## Gemini 離線驗收（A、C）

在專案根目錄執行，兩個指令都不會向 Gemini 送出請求。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/check_gemini.py
.\.venv\Scripts\python.exe scripts/check_gemini.py --check-env
```

- 第一個驗收指令使用公開情境 SC-001、SC-014 與模擬 HTTP 回應，走 make_llm、背景評分與報告流程。檢查引用、用量、逾時與限流重試。使用暫存用量檔，不需金鑰。測試通過代表串接流程正常，無法據此判斷模型準確度。
- `--check-env` 檢查目前視窗與根目錄 .env 的設定，視窗變數優先。檢查項目包含下節的 Gemini 模式、供應商、模型、金鑰、額度格式、HTTPX 代理初始化，以及平台寫入所需的 CSGUARD_API_KEY。失敗時回傳非零結束碼。未設每日上限或設為 0 時會警告。
- 請與 C 組確認正式模型和配額。檢查通過不代表金鑰有效或仍有可用額度。快速啟動固定使用 rule，正式驗收需依下節另外啟動 API。

## 評審切換與錯誤處理（A、C、D、F）

啟動前設定 `CSGUARD_JUDGE_MODE`，切換後重啟 API。直接啟動 Uvicorn 時需把變數載入程序環境。

- `rule` 讀取題目的預期答案，僅供流程驗證。
- `mock` 使用離線固定輸出，判定為待覆核，版本為 `mock-llm-v1`。此模式不呼叫外部服務。
- `llm` 在 API 啟動時呼叫 `make_llm()`。使用 Gemini 時設定 `CSGUARD_JUDGE_MODE=llm`、`LLM_PROVIDER=gemini`、`LLM_MODEL`、`LLM_API_KEY`、`LLM_DAILY_CALL_LIMIT`（每日請求數，含重試，依美國太平洋時間的日期重算）和 `LLM_MIN_INTERVAL_SECONDS`（免費方案每分鐘 5 次，設 13）。缺少模型或金鑰時，執行端點回傳 503 `judge_unavailable`。供應商留空或設為 mock 時只使用離線模擬，判定版本標為 `mock-llm-v1`。
- ShopBot FAQ embedding 使用獨立 Gemini adapter，需設定 `LLM_PROVIDER=gemini`、`LLM_API_KEY`、`LLM_EMBED_DAILY_CALL_LIMIT`、`LLM_EMBED_MODEL`（需與 `data/faq/vectors.json` 相同，預設 `gemini-embedding-001`）。embedding 有獨立每日額度檔 `.faq_embedding_usage.json`，不使用考官的 13 秒間隔、不重試；連線或服務失敗時回到原本 ShopBot 回覆。`LLM_EMBED_TIMEOUT_SECONDS` 可調單次請求逾時，預設 8 秒。
- Docker Compose 從本機 .env 將評審與 FAQ embedding 設定分別傳給 API、ShopBot 容器。重建請執行 `docker compose up -d --build`。映像檔包含考官讀取的 `docs/CS-Guard-spec.md`；兩種呼叫的每日用量各自存於持久化 state volume。
- 平台每個回合只呼叫一次 Adapter。逾時、HTTP 429 及伺服器錯誤由 Gemini Adapter 負責重試，平台不另行重送。無法解析的評審輸出交人工覆核。

評審例外會保留對話及檢索紀錄。請用 `turn_id` 關聯 turns 與 verdicts，兩個陣列可能長度不同。
批次的 `summary.errors` 和報告的 `errors` 會列出該回合的 turn_id、stage=judge、status=error 及 code（timeout、rate_limit 或 judge_error）。
後續回合仍可看到先前對話。錯誤回合沒有判定，統計時排除。若整批都無法判定，批次為 error。

## 背景測試與進度（A、D）

同步呼叫 `POST /runs` 仍回傳 200。若要背景執行，加上 `?background=true`，使用相同的 JSON 和 X-API-Key。
例如在已載入金鑰的 PowerShell 執行以下指令。

```powershell
$base = 'http://127.0.0.1:8000'
$job = Invoke-RestMethod -Method Post -Uri "$base/runs?background=true" -Headers @{'X-API-Key'=$env:CSGUARD_API_KEY} -ContentType 'application/json' -Body '{"scenario_ids":["SC-001","SC-042"]}'
Invoke-RestMethod -Uri "$base/runs/$($job.run_id)" | Select-Object status, summary
```

- 收到 202 後依 Location 或 run_id 每秒查詢一次 GET /runs/{run_id}。queued 等待中，running 執行中，done 和 error 都停止輪詢。
- summary.total 是要求的情境數，processed 包含已嘗試但失敗的情境，progress_pct 是整數百分比。完成後才提供對話及判定。
- 部分失敗時仍為 done，前端應檢查 summary.errors，每項含 position（從 0 起算）、scenario_id、code（情境層級為 timeout 或 scenario_error）。客服連線等情境層級錯誤會排除整題，評審錯誤只排除該回合。客服回覆被判為 fail 仍屬執行成功。
- 全部情境執行失敗時為 error。工作程序異常時 summary.error 為 worker_failed。SQLite 重啟將未完成批次標為 interrupted，保存最後進度，不自動重送或還原未完成批次的對話。記憶體模式重啟後不保留任務。
- 同一份 SQLite 僅允許一個 API 程序。背景工作依序執行，CSGUARD_QUEUE_CAPACITY 預設 8（含執行中的一批），滿載回 429 queue_full，不扣每日額度。同步請求不進佇列，兩種模式共用 API 配額。
- CSGUARD_AGENT_TIMEOUT_SECONDS 預設 30，適用於 ShopBot HTTP 單次網路操作。連線失敗、連線或連線池等待逾時、HTTP 429/502/503/504 最多重試兩次。讀寫逾時不重送，避免重複處理對話。評審重試規則見上方說明。

## SQLite 執行紀錄（A）

手動啟動 Uvicorn 預設使用記憶體。要保留往後的執行結果，請在專案根目錄用 PowerShell 啟動新的 API 程序。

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

## 平台元件與驗證方式

| 部分 | 狀態 | 接手 |
|---|---|---|
| 契約模型（`backend/app/models`） | 真的；輸出到 `contracts/` | 全員 |
| Runner、Reporter、API 路由 | 同步或背景執行，可選記憶體或 SQLite | A |
| ShopBot | 先套用規則，符合條件時才比對 FAQ。可用程序內或 HTTP 模式 | B |
| 模擬客戶 | 依腳本送出訊息批 | B |
| 政策檢索 | Runner 目前使用 KeywordRetriever。FAQ 向量只用於 ShopBot 分類 | C、A |
| 評審 | rule、mock、llm 三種模式，支援政策、訂單及應對規範引用 | C、A |
| LLMAdapter | Mock 與 Gemini，請從判定版本及用量確認實際使用的模式 | C |
| StorageAdapter | 記憶體與 SQLite | A |
| 前端 | 模擬、內部 live、公開報告與獨立盲標代理。校準統計目前由後端提供 | D |
| 資料 | 公開情境、訂單、政策及 FAQ，私人評估題另行保管 | E |

> **不要把 `run_injection.py` 的 100% 偵測率當成系統成效。**
> 規則式評審會讀情境的 expected，等於看過答案。它的用途是證明流程通、缺陷行為正確。
> 真正的偵測率、誤報率、kappa，要等 LLM 評審接上、人工標註完成後才有。

## 資料夾與負責人

| 路徑 | 角色 |
|---|---|
| `backend/app/api`、`core/runner.py`、`core/reporter.py`、`adapters/storage`、`docker-compose.yml`、`.github` | A |
| `shopbot/`、`core/simulator.py`、`adapters/agent` | B |
| `core/judge.py`、`core/rag/`、`adapters/llm` | C |
| `frontend/` | D |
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

### WP1 平台離線驗收

在專案根目錄使用已安裝 requirements.txt 的 Python 3.12 執行：

```sh
python scripts/platform_acceptance.py
```

報告寫入 `artifacts/platform-acceptance/summary.md` 和 `summary.json`，可用 `--output` 指定其他資料夾。同一路徑再次執行會更新報告。只記錄執行環境、基準提交、狀態和耗時，不輸出對話、金鑰或標註。任何驗收失敗、跳過或缺少效能數據時，指令回傳非零。直接執行 `python -m pytest -q` 也涵蓋這四項測試，但不產生摘要。

| 驗收 | 驗證內容 |
| --- | --- |
| A-01 效能 | 以公開 SC-001 生成 20 個獨立情境，每題 3 步。從送出背景任務到讀取報告須在 60 秒內完成，核對 60 個回合與判定。建題耗時不計入。 |
| A-02 流程 | 新增與編輯、版本衝突、D1 判定與引用、雙人盲標、第三人裁決、統計與 CSV 在重啟後一致。 |
| A-03 隔離 | 檢查受保護的盲標分頁，標註前後與重啟後內容一致。金鑰輪替後舊憑證及盲標代碼失效。 |
| A-04 中斷 | 獨立子程序在一批執行、一批排隊時異常退出。重啟標記 interrupted，不自動重跑。驗證已完成批次、再次接單與 SQLite 完整性。 |

使用暫存 SQLite、程序內 ShopBot 和 FastAPI TestClient。效能採 mock，其餘採 rule。這些結果不代表真實模型準確度、併發吞吐量或瀏覽器延遲。獨立盲標與前端代理另由 wp1-browser 工作驗證，Docker 重建測試由 compose 工作執行。CI 將四項測試分到 platform-acceptance 工作，摘要與下載檔保留於 Actions，下載檔設定保留 14 天。

[LINE Webhook 本機驗收與 A、B 組交接](docs/wp1-line-webhook.md)

[F14 LINE 即時對話、Gemini 與規則考官展示步驟](docs/wp1-line-demo.md)
